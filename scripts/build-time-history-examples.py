"""Rebuild the bundled synthetic ground motions and wind speed record with their recorded OpenSees time histories."""

from hashlib import file_digest
import json
from math import cos, exp, pi, sqrt
from random import Random

from windforma.time_history import GRAVITY_M_S2, analyze_ground_motion, analyze_gust
from windforma.workspace_example import (FRAME_LOADS, FRAME_MODEL, FRAME_SCHEDULE, GUST_HISTORY, GUST_RECORD, SEISMIC_MODEL,
                                         SEISMIC_RECORD, SEISMIC_RECORDS, TOWER)


STEP_S = 0.01
DURATION_S = 24.0
RISE_S = 3.0
STRONG_S = 11.0
DECAY_PER_S = 0.4
GROUND_RAD_S = 15.0
GROUND_DAMPING = 0.6
FILTER_RAD_S = 1.5
FILTER_DAMPING = 0.6
HARMONICS = 600
TOP_RAD_S = 120.0
COMPONENTS = {"x": (20240117, 0.25), "y": (20240118, 0.18)}
WIND_SEED = 20240119
WIND_STEP_S = 0.25
WIND_DURATION_S = 180.0
WIND_MEAN_M_S = 20.0
WIND_INTENSITY = 0.17
WIND_LENGTH_SCALE_M = 120.0
WIND_HARMONICS = 360
MODEL = {
    "schema_version": 1,
    "story_heights_m": [4.0] * 10,
    "story_mass_kg": [220000] * 9 + [180000],
    "column_lines_x_m": [-6.0, 0.0, 6.0],
    "column_lines_y_m": [-6.5, 0.0, 6.5],
    "youngs_modulus_pa": 30e9,
    "poisson_ratio": 0.2,
    "column_width_x_m": 0.7,
    "column_depth_y_m": 0.7,
    "beam_width_m": 0.4,
    "beam_depth_m": 0.7,
    "damping_ratio": 0.05,
    "p_delta_gravity_factor": 1.0,
    "modes": 9,
    "record_scale": {"x": 1.0, "y": 1.0},
    "steps_per_sample": None,
}


def spectrum(omega):
    ground = (GROUND_RAD_S**4 + 4 * GROUND_DAMPING**2 * GROUND_RAD_S**2 * omega**2) / (
        (GROUND_RAD_S**2 - omega**2)**2 + 4 * GROUND_DAMPING**2 * GROUND_RAD_S**2 * omega**2)
    low_cut = omega**4 / ((FILTER_RAD_S**2 - omega**2)**2 + 4 * FILTER_DAMPING**2 * FILTER_RAD_S**2 * omega**2)
    return ground * low_cut


def envelope(t):
    if t < RISE_S:
        return (t / RISE_S)**2
    return 1.0 if t <= STRONG_S else exp(-DECAY_PER_S * (t - STRONG_S))


def ground_motion(seed, peak_g):
    random = Random(seed)
    step = TOP_RAD_S / HARMONICS
    waves = [((j + 0.5) * step, random.uniform(0, 2 * pi)) for j in range(HARMONICS)]
    amplitudes = [sqrt(2 * spectrum(omega) * step) for omega, _ in waves]
    times = [k * STEP_S for k in range(round(DURATION_S / STEP_S) + 1)]
    values = [envelope(t) * sum(a * cos(omega * t + phase) for a, (omega, phase) in zip(amplitudes, waves, strict=True))
              for t in times]
    scale = peak_g / max(map(abs, values))
    rows = ["time_s,acceleration_g", *(f"{t:.2f},{scale * value:.6f}" for t, value in zip(times, values, strict=True))]
    return ("\n".join(rows) + "\n").encode()


def von_karman(frequency):
    reduced = frequency * WIND_LENGTH_SCALE_M / WIND_MEAN_M_S
    return 4 * (WIND_INTENSITY * WIND_MEAN_M_S)**2 * WIND_LENGTH_SCALE_M / WIND_MEAN_M_S / (1 + 70.8 * reduced**2)**(5 / 6)


def wind_speed():
    random = Random(WIND_SEED)
    step = 0.5 / WIND_STEP_S / WIND_HARMONICS
    waves = [((j + 0.5) * step, random.uniform(0, 2 * pi)) for j in range(WIND_HARMONICS)]
    amplitudes = [sqrt(2 * von_karman(frequency) * step) for frequency, _ in waves]
    times = [k * WIND_STEP_S for k in range(round(WIND_DURATION_S / WIND_STEP_S) + 1)]
    gusts = [sum(a * cos(2 * pi * frequency * t + phase) for a, (frequency, phase) in zip(amplitudes, waves, strict=True))
             for t in times]
    offset = WIND_MEAN_M_S - sum(gusts) / len(gusts)
    rows = ["time_s,along_wind_m_s", *(f"{t:.2f},{offset + gust:.4f}" for t, gust in zip(times, gusts, strict=True))]
    return ("\n".join(rows) + "\n").encode()


def require_verified(report, name):
    if not report["verified"]:
        failed = [check for check, passed in report["checks"].items() if not passed]
        raise SystemExit(f"The {name} example did not pass verification: {', '.join(failed)}")


def store(path, report):
    path.write_text(json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    with path.open("rb") as stream:
        print(path.parent.name, path.name, file_digest(stream, "sha256").hexdigest())


def main():
    model = (json.dumps(MODEL, indent=2) + "\n").encode()
    records = {axis: ground_motion(*settings) for axis, settings in COMPONENTS.items()}
    report = analyze_ground_motion(model, records)
    require_verified(report, "seismic")
    SEISMIC_MODEL.parent.mkdir(exist_ok=True)
    SEISMIC_MODEL.write_bytes(model)
    for axis, raw in records.items():
        SEISMIC_RECORDS[axis].write_bytes(raw)
    peak = max(component["peak_ground_acceleration_m_s2"] for component in report["excitation"]["components"].values())
    print(f"peak ground acceleration {peak / GRAVITY_M_S2:.3f} g")
    store(SEISMIC_RECORD, report)
    wind = wind_speed()
    gust = analyze_gust(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(), wind)
    require_verified(gust, "gust")
    GUST_RECORD.parent.mkdir(exist_ok=True)
    GUST_RECORD.write_bytes(wind)
    excitation = gust["excitation"]
    print(f"turbulence intensity {excitation['turbulence_intensity']:.3f}, peak load factor {excitation['peak_load_factor']:.3f}, "
          f"{gust['steps_per_sample']} steps per sample")
    store(GUST_HISTORY, gust)


if __name__ == "__main__":
    main()
