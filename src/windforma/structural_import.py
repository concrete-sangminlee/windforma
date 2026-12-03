"""Check a structural load CSV against a pressure field and an independent OpenSees frame."""

import csv
from hashlib import file_digest, sha256
from io import StringIO
from math import hypot, isfinite
from pathlib import Path

from .config import Job
from .results import PRESSURE_INTEGRATION_LIMIT
from .stl_story_loads import read_story_schedule
from .stl_summary import read_stl_summary


ABSOLUTE_TOLERANCE = 1e-5
RELATIVE_TOLERANCE = 1e-8
FORCE_KEYS = tuple(f"force_{axis}_n" for axis in "xyz")
COUPLE_KEYS = tuple(f"couple_{axis}_nm" for axis in "xyz")
COORD_KEYS = tuple(f"node_{axis}_m" for axis in "xyz")
SECTION = {"area_m2": 1.0, "youngs_modulus_pa": 30e9, "shear_modulus_pa": 12.5e9,
           "torsion_constant_m4": 0.1406, "iy_m4": 1/12, "iz_m4": 1/12}


def load_rows(raw, stories, direction, selection):
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = {"load_case", "wind_from_deg", "story_id", "z_min_m", "z_max_m", *COORD_KEYS, *FORCE_KEYS, *COUPLE_KEYS}
    if not table.fieldnames or not columns.issubset(table.fieldnames) or len(set(table.fieldnames)) != len(table.fieldnames):
        raise ValueError("use a Windforma structural loads CSV with node forces and couples in SI units")
    rows = list(table)
    cases = {row["load_case"] for row in rows}
    if not cases or "" in cases or None in cases:
        raise ValueError("the structural CSV requires named load cases")
    if selection is None:
        if len(cases) != 1:
            raise ValueError("select one load case from the directional CSV with --load-case")
        selection = next(iter(cases))
    selected = [row for row in rows if row["load_case"] == selection]
    by_id = {row["story_id"]: row for row in selected}
    if len(by_id) != len(selected) or set(by_id) != {story.identifier for story in stories}:
        raise ValueError("selected load case must contain exactly one row for each scheduled story")
    loads = []
    for story in stories:
        row = by_id[story.identifier]
        try:
            geometry = tuple(float(row[key]) for key in ("z_min_m", "z_max_m", *COORD_KEYS))
            vector = tuple(float(row[key]) for key in (*FORCE_KEYS, *COUPLE_KEYS))
            bearing = float(row["wind_from_deg"])
        except (TypeError, ValueError) as error:
            raise ValueError(f"invalid numeric structural CSV value for {story.identifier}") from error
        if (geometry != (story.bottom, story.top, *story.node) or bearing != direction
                or not all(map(isfinite, vector))):
            raise ValueError(f"check the structural node, interval, wind direction and finite loads for {story.identifier}")
        loads.append(vector)
    return selection, loads


def solve_frame(ops, stories, loads):
    import numpy as np

    elevations = [0.0, *(story.node[2] for story in stories)]
    if any(top <= bottom for bottom, top in zip(elevations, elevations[1:])):
        raise ValueError("the fixed-base reference frame requires strictly increasing node heights above ground")
    base = (*stories[0].node[:2], 0.0)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("run the structural check in a fresh OpenSees interpreter")
    ops.wipe()
    try:
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        ops.node(1, *base)
        ops.fix(1, 1, 1, 1, 1, 1, 1)
        ops.geomTransf("Linear", 1, 0, 1, 0)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        for tag, (story, load) in enumerate(zip(stories, loads, strict=True), 1):
            ops.node(tag + 1, *story.node)
            ops.element("elasticBeamColumn", tag, tag, tag + 1, SECTION["area_m2"], SECTION["youngs_modulus_pa"],
                        SECTION["shear_modulus_pa"], SECTION["torsion_constant_m4"], SECTION["iy_m4"], SECTION["iz_m4"], 1)
            ops.load(tag + 1, *load)
        ops.constraints("Plain")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.algorithm("Linear")
        ops.integrator("LoadControl", 1)
        ops.analysis("Static")
        if ops.analyze(1) != 0:
            raise ValueError("OpenSees could not solve the fixed-base reference frame")
        ops.reactions()
        reaction = np.array(ops.nodeReaction(1))
        joint_actions = np.zeros((len(stories) + 1, 6))
        for tag in range(1, len(stories) + 1):
            joint_actions[tag-1:tag+1] += np.array(ops.eleForce(tag)).reshape(2, 6)
        return base, reaction, joint_actions[1:]
    finally:
        ops.wipe()


def verify_story_import(case: Path, loads_raw: bytes, schedule_raw: bytes, selection: str | None = None) -> dict:
    try:
        import numpy as np
        import openseespy.opensees as ops
        from .structural_pressure import integrate_story_pressures
    except (ImportError, RuntimeError) as error:
        raise ValueError("install Windforma with the structural extra on a supported OpenSeesPy platform") from error

    job = Job.read_case(case)
    summary, summary_hash = read_stl_summary(case, job)
    audit = summary["pressure_integration"]
    if audit["patch"] != "building":
        raise ValueError("structural verification requires target building pressures")
    table = case / "building_pressure.csv"
    with table.open("rb") as stream:
        table_hash = file_digest(stream, "sha256").hexdigest()
    if table_hash != audit.get("table_sha256"):
        raise ValueError("building pressure CSV differs from the OpenFOAM summary fingerprint")
    paths = list((case / "VTK").rglob("building.vtp")) if (case / "VTK").is_dir() else [case / "building.vtp"]
    if len(paths) != 1 or not paths[0].is_file():
        raise ValueError("provide the final native building pressure VTP for this case")
    stories = read_story_schedule(schedule_raw)
    name, loads = load_rows(loads_raw, stories, job.wind.from_deg, selection)
    bands = integrate_story_pressures(paths[0], table, job.solver.iterations, job.wind.air_density_kg_m3, stories, audit["face_count"])
    base, reaction, recovered = solve_frame(ops, stories, loads)
    origin_reaction = reaction.copy()
    origin_reaction[3:] += np.cross(base, reaction[:3])

    def close(actual, target):
        return bool(np.allclose(actual, target, atol=ABSOLUTE_TOLERANCE, rtol=RELATIVE_TOLERANCE))

    rows = []
    for story, band, applied, measured in zip(stories, bands, loads, recovered, strict=True):
        expected = band.copy()
        expected[3:] -= np.cross(story.node, band[:3])
        rows.append({"id": story.identifier, "node_xyz_m": story.node, "z_min_m": story.bottom, "z_max_m": story.top,
                     "pressure_at_node": expected.tolist(), "imported_at_node": applied, "element_end_actions": measured.tolist(),
                     "matches": close(applied, expected) and close(measured, expected)})

    target = bands.sum(axis=0)
    integrated = np.array([*audit["integrated_pressure_force_xyz_n"], *audit["integrated_pressure_moment_xyz_nm"]])
    native = np.array([*audit["openfoam_pressure_force_xyz_n"], *audit["openfoam_pressure_moment_xyz_nm"]])
    scale = job.wind.dynamic_pressure_pa * summary["projected_bounding_box_area_m2"]
    if (integrated.shape != (6,) or native.shape != (6,) or not np.isfinite(integrated).all()
            or not np.isfinite(native).all() or not isfinite(scale) or scale <= 0):
        raise ValueError("invalid pressure reference resultants or normalization area")
    with paths[0].open("rb") as stream:
        surface_hash = file_digest(stream, "sha256").hexdigest()
    force_error = float(np.max(np.abs(origin_reaction[:3] + native[:3])) / scale)
    moment_error = float(np.max(np.abs(origin_reaction[3:] + native[3:])) / (scale * job.building.height_m))
    checks = {"all_story_components": all(row["matches"] for row in rows), "pressure_integration": close(target, integrated),
              "support_equilibrium": close(-origin_reaction, target),
              "openfoam_pressure_resultant": max(force_error, moment_error) <= PRESSURE_INTEGRATION_LIMIT}
    return {"schema_version": 1, "kind": "opensees_story_import", "verified": all(checks.values()), "checks": checks,
            "load_case": name, "wind_from_deg": job.wind.from_deg, "numerical_screening": summary["quality"]["status"],
            "component_order": ["Fx_N", "Fy_N", "Fz_N", "Mx_Nm", "My_Nm", "Mz_Nm"],
            "opensees_version": ops.version(), "openfoam_build": summary["run"]["openfoam_build"],
            "frame": {"type": "fixed_base_linear_elastic_3d_cantilever", "base_xyz_m": base, "section": SECTION},
            "stories": rows, "pressure_at_origin": target.tolist(), "reaction_at_support": reaction.tolist(),
            "reaction_at_origin": origin_reaction.tolist(), "openfoam_pressure_at_origin": native.tolist(),
            "base_shear_n": hypot(*origin_reaction[:2]), "overturning_moment_nm": hypot(*origin_reaction[3:5]),
            "native_coefficient_errors": {"force": force_error, "moment": moment_error, "limit": PRESSURE_INTEGRATION_LIMIT,
                                         "force_scale_n": scale, "moment_scale_nm": scale * job.building.height_m},
            "component_tolerances": {"relative": RELATIVE_TOLERANCE, "absolute_n_or_nm": ABSOLUTE_TOLERANCE},
            "sha256": {"source_summary": summary_hash, "pressure_table": table_hash,
                       "pressure_vtp": surface_hash,
                       "structural_csv": sha256(loads_raw).hexdigest(), "schedule_csv": sha256(schedule_raw).hexdigest()}}
