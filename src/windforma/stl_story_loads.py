"""Transfer tributary wall pressures to structural nodes and check equilibrium."""

import csv
from hashlib import sha256
from io import StringIO
from math import fsum, isclose, isfinite
from pathlib import Path
from typing import NamedTuple

from .config import Job
from .directional_envelope import angular_coverage, range_with_angles
from .stl_bands import stl_bands
from .stl_comparison import compare_stl_solves
from .stl_directional import stl_study_cases
from .stl_pressure import cross
from .stl_summary import read_stl_summary


FORCE_KEYS = tuple(f"force_{axis}_n" for axis in "xyz")
COUPLE_KEYS = tuple(f"couple_{axis}_nm" for axis in "xyz")


class Story(NamedTuple):
    identifier: str
    bottom: float
    top: float
    node: tuple[float, float, float]


def read_story_schedule(raw: bytes) -> list[Story]:
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    numeric = ("z_min_m", "z_max_m", "node_x_m", "node_y_m", "node_z_m")
    columns = {"id", *numeric}
    if not table.fieldnames or not columns.issubset(table.fieldnames) or len(set(table.fieldnames)) != len(table.fieldnames):
        raise ValueError("story schedule needs unique id, z_min_m, z_max_m and node_{x,y,z}_m columns")
    stories = []
    identifiers = set()
    for row in table:
        try:
            identifier = row["id"].strip()
            lower, upper, x, y, z = (float(row[name]) for name in numeric)
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"invalid story at line {table.line_num}") from error
        if not identifier or identifier in identifiers or not all(map(isfinite, (lower, upper, x, y, z))) or lower >= upper:
            raise ValueError(f"invalid story ID, band, or node at line {table.line_num}")
        identifiers.add(identifier)
        stories.append(Story(identifier, lower, upper, (x, y, z)))
    stories.sort(key=lambda story: story.bottom)
    if not stories or any(first.top != second.bottom for first, second in zip(stories, stories[1:])):
        raise ValueError("story tributary bands must be contiguous and non-overlapping")
    return stories


def match_loads(actual: tuple, expected: tuple) -> bool:
    return all(isclose(a, b, rel_tol=1e-9, abs_tol=1e-7)
               for values, targets in zip(actual, expected, strict=True)
               for a, b in zip(values, targets, strict=True))


def transfer_story_loads(case: Path, schedule: Path) -> dict:
    return transfer_story_loads_data(case, schedule.read_bytes())


def transfer_story_loads_data(case: Path, raw: bytes) -> dict:
    stories = read_story_schedule(raw)
    job = Job.read_case(case)
    report, digest = read_stl_summary(case, job)
    edges = [stories[0].bottom, *(story.top for story in stories)]
    bands = stl_bands(case, edges)["bands"]
    rows = []
    reconstructed = []
    for story, band in zip(stories, bands, strict=True):
        force = band["pressure_force_xyz_n"]
        origin_moment = band["pressure_base_moment_xyz_nm"]
        lever = cross(story.node, force)
        couple = tuple(moment - offset for moment, offset in zip(origin_moment, lever, strict=True))
        reconstructed.append(tuple(a + b for a, b in zip(couple, lever, strict=True)))
        rows.append({"id": story.identifier, "z_min_m": story.bottom, "z_max_m": story.top,
                     "node_xyz_m": story.node, "force_xyz_n": force, "couple_xyz_nm": couple})

    force = tuple(fsum(row["force_xyz_n"][axis] for row in rows) for axis in range(3))
    moment = tuple(fsum(row[axis] for row in reconstructed) for axis in range(3))
    audit = report["pressure_integration"]
    targets = (audit["integrated_pressure_force_xyz_n"], audit["integrated_pressure_moment_xyz_nm"])
    matches = match_loads((force, moment), targets)
    return {
        "schema_version": 1, "kind": "stl_story_pressure_loads", "schedule_sha256": sha256(raw).hexdigest(),
        "source_summary_sha256": digest, "canonical_sha256": report["mesh"]["canonical_sha256"],
        "openfoam_build": report["run"]["openfoam_build"], "wind_from_deg": job.wind.from_deg,
        "screening_status": report["quality"]["status"], "stories": rows,
        "conservation": {"force_xyz_n": force, "origin_moment_xyz_nm": moment,
                         "pressure_audit_force_xyz_n": targets[0], "pressure_audit_origin_moment_xyz_nm": targets[1],
                         "matches_pressure_audit": matches},
    }


def compare_context_story_loads(baseline: Path, candidate: Path, schedule: Path) -> dict:
    comparison = compare_stl_solves(baseline, candidate, context_experiment=True)
    first, second = (transfer_story_loads(case, schedule) for case in (baseline, candidate))
    if first["schedule_sha256"] != second["schedule_sha256"]:
        raise ValueError("surroundings story comparison requires the same schedule")

    rows, translated = [], []
    for a, b in zip(first["stories"], second["stories"], strict=True):
        force = tuple(new - old for old, new in zip(a["force_xyz_n"], b["force_xyz_n"], strict=True))
        couple = tuple(new - old for old, new in zip(a["couple_xyz_nm"], b["couple_xyz_nm"], strict=True))
        translated.append(tuple(x + y for x, y in zip(couple, cross(a["node_xyz_m"], force), strict=True)))
        rows.append({"id": a["id"], "node_xyz_m": a["node_xyz_m"], "force_change_xyz_n": force,
                     "couple_change_xyz_nm": couple, "baseline": a, "candidate": b})
    force = tuple(fsum(row["force_change_xyz_n"][axis] for row in rows) for axis in range(3))
    moment = tuple(fsum(row[axis] for row in translated) for axis in range(3))
    expected = tuple(tuple(new - old for old, new in zip(first["conservation"][key], second["conservation"][key], strict=True))
                     for key in ("pressure_audit_force_xyz_n", "pressure_audit_origin_moment_xyz_nm"))
    conserved = (first["conservation"]["matches_pressure_audit"] and second["conservation"]["matches_pressure_audit"]
                 and match_loads((force, moment), expected))
    return {
        "schema_version": 1, "kind": "stl_surroundings_story_comparison", "schedule_sha256": first["schedule_sha256"],
        "summary_sha256": comparison["summary_sha256"], "wind_from_deg": first["wind_from_deg"],
        "context": comparison["context"], "both_screening_passed": comparison["both_screening_passed"],
        "stories": rows, "conservation": {"force_change_xyz_n": force, "origin_moment_change_xyz_nm": moment,
                                        "matches_pressure_audit": conserved},
    }


def story_load_csv(reports: list[tuple[str, dict]]) -> bytes:
    if any(not item["conservation"]["matches_pressure_audit"] for _, item in reports):
        raise ValueError("structural load export requires conservation in every direction")
    table = StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(("load_case", "wind_from_deg", "story_id", "z_min_m", "z_max_m", "node_x_m", "node_y_m", "node_z_m",
                     *FORCE_KEYS, *COUPLE_KEYS))
    for name, item in reports:
        for story in item["stories"]:
            writer.writerow((name, item["wind_from_deg"], story["id"], story["z_min_m"], story["z_max_m"],
                             *story["node_xyz_m"], *story["force_xyz_n"], *story["couple_xyz_nm"]))
    return table.getvalue().encode("utf-8")


def story_envelopes(reports: list[tuple[str, dict]]) -> list[dict]:
    ordered = sorted(reports, key=lambda pair: pair[1]["wind_from_deg"])
    case_by_angle = {report["wind_from_deg"]: name for name, report in ordered}
    angles = list(case_by_angle)
    envelopes = []
    for same_story in zip(*(report["stories"] for _, report in ordered), strict=True):
        first = same_story[0]
        vectors = [(*row["force_xyz_n"], *row["couple_xyz_nm"]) for row in same_story]
        components = {}
        for key, values in zip((*FORCE_KEYS, *COUPLE_KEYS), zip(*vectors, strict=True), strict=True):
            extrema = range_with_angles(list(zip(angles, values, strict=True)), key)
            components[key] = {bound: {**sample, "load_case": case_by_angle[sample["wind_from_deg"]]}
                               for bound, sample in extrema.items()}
        envelopes.append({"id": first["id"], "z_min_m": first["z_min_m"], "z_max_m": first["z_max_m"],
                          "node_xyz_m": first["node_xyz_m"], "components": components})
    return envelopes


def collect_story_load_cases(study: Path, schedule: bytes, require_converged: bool = False) -> tuple[bytes, dict]:
    cases = stl_study_cases(study)
    reports = [(case.name, transfer_story_loads_data(case, schedule)) for case, _ in cases]
    identities = {(item["schedule_sha256"], item["canonical_sha256"], item["openfoam_build"]) for _, item in reports}
    if len(identities) != 1:
        raise ValueError("structural load cases require the same story schedule, STL, and OpenFOAM build")
    content = story_load_csv(reports)
    if require_converged and any(item["screening_status"] != "screening_checks_passed" for _, item in reports):
        raise ValueError("structural load export requires each direction to pass numerical screening")
    schedule_hash, geometry_hash, build = identities.pop()
    return content, {
        "schema_version": 1, "kind": "stl_structural_load_cases",
        "output_sha256": sha256(content).hexdigest(), "schedule_sha256": schedule_hash,
        "canonical_sha256": geometry_hash, "openfoam_build": build,
        "angular_coverage": angular_coverage([report for _, report in reports]), "story_envelopes": story_envelopes(reports),
        "load_cases": [{"id": name, "wind_from_deg": item["wind_from_deg"],
                        "screening_status": item["screening_status"], "source_summary_sha256": item["source_summary_sha256"],
                        "story_count": len(item["stories"])} for name, item in reports],
    }


def export_story_load_cases(study: Path, schedule: Path, output: Path, require_converged: bool = False) -> dict:
    content, manifest = collect_story_load_cases(study, schedule.read_bytes(), require_converged)
    with output.open("xb") as stream:
        stream.write(content)
    return {**manifest, "output": str(output)}
