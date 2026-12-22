"""Rebuild the bundled ten-floor tower frame inputs and its recorded OpenSees analysis."""

from hashlib import file_digest
import json

from windforma.config import Job
from windforma.frame_analysis import analyze_frame
from windforma.stl_story_loads import read_story_schedule, story_load_csv
from windforma.stl_summary import read_stl_summary
from windforma.structural_pressure import integrate_story_pressures
from windforma.workspace_example import (
    COLUMN_BARS, FRAME_BEAMS, FRAME_COMBINATION, FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, TOWER,
)


FLOORS = 10
FLOOR_HEIGHT_M = 4.0
MASS_CENTER_XY_M = (-3.0, 0.0)
MODEL = {
    "schema_version": 1,
    "column_lines_x_m": [-9.0, -3.0, 3.0],
    "column_lines_y_m": [-6.5, 0.0, 6.5],
    "youngs_modulus_pa": 30e9,
    "poisson_ratio": 0.2,
    "column_width_x_m": 0.7,
    "column_depth_y_m": 0.7,
    "beam_width_m": 0.4,
    "beam_depth_m": 0.7,
    "mass_kg_by_story": {**{f"L{k:02d}": 220000 for k in range(1, FLOORS)}, f"L{FLOORS:02d}": 180000},
    "first_mode_damping_ratio": 0.02,
    "ramp_s": 1.5,
    "duration_s": 6.0,
    "time_steps": 1200,
    "modes": 9,
}


def schedule_csv():
    rows = ["id,z_min_m,z_max_m,node_x_m,node_y_m,node_z_m"]
    for k in range(1, FLOORS + 1):
        z = FLOOR_HEIGHT_M * k
        lower = -1.0 if k == 1 else z - FLOOR_HEIGHT_M / 2
        upper = 41.0 if k == FLOORS else z + FLOOR_HEIGHT_M / 2
        rows.append(f"L{k:02d},{lower:g},{upper:g},{MASS_CENTER_XY_M[0]:g},{MASS_CENTER_XY_M[1]:g},{z:g}")
    return ("\n".join(rows) + "\n").encode()


def story_loads(schedule):
    job = Job.read_case(TOWER)
    summary, digest = read_stl_summary(TOWER, job)
    audit = summary["pressure_integration"]
    stories = read_story_schedule(schedule)
    bands = integrate_story_pressures(TOWER / "building.vtp", TOWER / "building_pressure.csv", job.solver.iterations,
                                      job.wind.air_density_kg_m3, stories, audit["face_count"])
    rows = []
    for story, band in zip(stories, bands, strict=True):
        x, y, z = story.node
        fx, fy, fz, mx, my, mz = (float(v) for v in band)
        couple = (mx - (y * fz - z * fy), my - (z * fx - x * fz), mz - (x * fy - y * fx))
        rows.append({"id": story.identifier, "z_min_m": story.bottom, "z_max_m": story.top, "node_xyz_m": story.node,
                     "force_xyz_n": (fx, fy, fz), "couple_xyz_nm": couple})
    report = {"wind_from_deg": job.wind.from_deg, "stories": rows, "conservation": {"matches_pressure_audit": True},
              "source_summary_sha256": digest}
    return story_load_csv([("tower-045", report)])


def main():
    schedule = schedule_csv()
    loads = story_loads(schedule)
    model = (json.dumps(MODEL, indent=2) + "\n").encode()
    report = analyze_frame(TOWER, loads, schedule, model, combination=FRAME_COMBINATION, beam_materials=FRAME_BEAMS,
                           column_bars=COLUMN_BARS)
    if not report["verified"]:
        failed = [name for name, passed in report["checks"].items() if not passed]
        raise SystemExit(f"The tower frame did not pass verification: {', '.join(failed)}")
    FRAME_SCHEDULE.write_bytes(schedule)
    FRAME_LOADS.write_bytes(loads)
    FRAME_MODEL.write_bytes(model)
    FRAME_RECORD.write_text(json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    with FRAME_RECORD.open("rb") as stream:
        print(FRAME_RECORD.name, file_digest(stream, "sha256").hexdigest())


if __name__ == "__main__":
    main()
