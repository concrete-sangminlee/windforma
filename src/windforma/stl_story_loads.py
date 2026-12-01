"""Transfer tributary wall pressures to structural nodes and check equilibrium."""

import csv
from hashlib import sha256
from io import StringIO
from math import fsum, isclose, isfinite
from pathlib import Path
from typing import NamedTuple

from .config import Job
from .stl_bands import stl_bands
from .stl_directional import stl_study_cases
from .stl_pressure import cross
from .stl_summary import read_stl_summary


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


def transfer_story_loads(case: Path, schedule: Path) -> dict:
    raw = schedule.read_bytes()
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
    matches = all(isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-7)
                  for values, target in zip((force, moment), targets, strict=True)
                  for actual, expected in zip(values, target, strict=True))
    return {
        "schema_version": 1, "kind": "stl_story_pressure_loads", "schedule_sha256": sha256(raw).hexdigest(),
        "source_summary_sha256": digest, "canonical_sha256": report["mesh"]["canonical_sha256"],
        "openfoam_build": report["run"]["openfoam_build"], "wind_from_deg": job.wind.from_deg,
        "screening_status": report["quality"]["status"], "stories": rows,
        "conservation": {"force_xyz_n": force, "origin_moment_xyz_nm": moment,
                         "pressure_audit_force_xyz_n": targets[0], "pressure_audit_origin_moment_xyz_nm": targets[1],
                         "matches_pressure_audit": matches},
    }


def export_story_load_cases(study: Path, schedule: Path, output: Path, require_converged: bool = False) -> dict:
    cases = stl_study_cases(study)
    reports = [(case.name, transfer_story_loads(case, schedule)) for case, _ in cases]
    identities = {(item["schedule_sha256"], item["canonical_sha256"], item["openfoam_build"]) for _, item in reports}
    if len(identities) != 1:
        raise ValueError("structural load cases require the same story schedule, STL, and OpenFOAM build")
    if any(not item["conservation"]["matches_pressure_audit"] for _, item in reports):
        raise ValueError("structural load export requires conservation in every direction")
    if require_converged and any(item["screening_status"] != "screening_checks_passed" for _, item in reports):
        raise ValueError("structural load export requires each direction to pass numerical screening")
    table = StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(("load_case", "wind_from_deg", "story_id", "z_min_m", "z_max_m", "node_x_m", "node_y_m", "node_z_m",
                     "force_x_n", "force_y_n", "force_z_n", "couple_x_nm", "couple_y_nm", "couple_z_nm"))
    for name, item in reports:
        for story in item["stories"]:
            writer.writerow((name, item["wind_from_deg"], story["id"], story["z_min_m"], story["z_max_m"],
                             *story["node_xyz_m"], *story["force_xyz_n"], *story["couple_xyz_nm"]))
    content = table.getvalue().encode("utf-8")
    with output.open("xb") as stream:
        stream.write(content)
    schedule_hash, geometry_hash, build = identities.pop()
    return {
        "schema_version": 1, "kind": "stl_structural_load_cases", "output": str(output),
        "output_sha256": sha256(content).hexdigest(), "schedule_sha256": schedule_hash,
        "canonical_sha256": geometry_hash, "openfoam_build": build,
        "load_cases": [{"id": name, "wind_from_deg": item["wind_from_deg"],
                        "screening_status": item["screening_status"], "source_summary_sha256": item["source_summary_sha256"],
                        "story_count": len(item["stories"])} for name, item in reports],
    }
