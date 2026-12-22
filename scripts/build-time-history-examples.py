"""Rebuild the bundled synthetic ground motions and wind speed record, and solve each example with the command a user runs."""

from hashlib import sha256
import json
from math import cos, exp, pi, sqrt
from random import Random
import subprocess
import sys

from windforma.time_history import GRAVITY_M_S2
from windforma.workspace_example import (COLUMN_BARS, GUST_HISTORY, GUST_RECORD, SEISMIC_BEAMS, SEISMIC_MODEL, SEISMIC_RECORD,
                                         SEISMIC_RECORDS, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN,
                                         SUITE_DRIFT_LIMIT_PCT, SUITE_GRAVITY, SUITE_RECORD, SUITE_RECORDS, SUITE_TARGET)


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
SUITE_STEP_S = 0.02
SUITE_DURATION_S = 20.0
SUITE = (
    (20240201, 0.30, 0.24, 15.0, 9.0),
    (20240203, 0.24, 0.21, 11.0, 11.0),
    (20240205, 0.34, 0.25, 19.0, 8.0),
    (20240207, 0.27, 0.20, 13.0, 10.0),
    (20240209, 0.22, 0.19, 9.0, 12.0),
    (20240211, 0.31, 0.27, 17.0, 9.5),
    (20240213, 0.26, 0.18, 21.0, 8.5),
)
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


def spectrum(omega, ground_rad_s):
    ground = (ground_rad_s**4 + 4 * GROUND_DAMPING**2 * ground_rad_s**2 * omega**2) / (
        (ground_rad_s**2 - omega**2)**2 + 4 * GROUND_DAMPING**2 * ground_rad_s**2 * omega**2)
    low_cut = omega**4 / ((FILTER_RAD_S**2 - omega**2)**2 + 4 * FILTER_DAMPING**2 * FILTER_RAD_S**2 * omega**2)
    return ground * low_cut


def envelope(t, strong_s):
    if t < RISE_S:
        return (t / RISE_S)**2
    return 1.0 if t <= strong_s else exp(-DECAY_PER_S * (t - strong_s))


def ground_motion(seed, peak_g, step_s=STEP_S, duration_s=DURATION_S, ground_rad_s=GROUND_RAD_S, strong_s=STRONG_S):
    random = Random(seed)
    step = TOP_RAD_S / HARMONICS
    waves = [((j + 0.5) * step, random.uniform(0, 2 * pi)) for j in range(HARMONICS)]
    amplitudes = [sqrt(2 * spectrum(omega, ground_rad_s) * step) for omega, _ in waves]
    times = [k * step_s for k in range(round(duration_s / step_s) + 1)]
    values = [envelope(t, strong_s) * sum(a * cos(omega * t + phase) for a, (omega, phase) in zip(amplitudes, waves, strict=True))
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


def solved(path, action, *options):
    completed = subprocess.run([sys.executable, "-m", "windforma", action, *options], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, check=False)
    if completed.returncode != 0:
        raise SystemExit(f"The {path.parent.name} example did not pass verification")
    path.write_bytes(completed.stdout)
    print(path.parent.name, path.name, sha256(completed.stdout).hexdigest())
    return json.loads(completed.stdout)


def live_loads(choice):
    return ("--live-load", repr(choice["live_load_kn_m2"]), "--roof-live-load", repr(choice["roof_live_load_kn_m2"]),
            *(("--parking-or-assembly",) if choice["parking_or_assembly"] else ()))


def beam_materials(choice):
    return ("--concrete-strength", repr(choice["concrete_strength_mpa"]), "--rebar-yield", repr(choice["rebar_yield_mpa"]),
            "--stirrup-yield", repr(choice["stirrup_yield_mpa"]), "--bar-centre", repr(choice["bar_centre_mm"]), "--column-bars", str(COLUMN_BARS))


def build_suite():
    SUITE_RECORD.parent.mkdir(exist_ok=True)
    for (_, paths), (seed, peak_x, peak_y, ground_rad_s, strong_s) in zip(SUITE_RECORDS, SUITE, strict=True):
        for offset, (axis, peak_g) in enumerate((("x", peak_x), ("y", peak_y))):
            paths[axis].write_bytes(ground_motion(seed + offset, peak_g, SUITE_STEP_S, SUITE_DURATION_S, ground_rad_s, strong_s))
    summary = solved(SUITE_RECORD, "analyze-ground-motion-suite", "--drift-limit-pct", SUITE_DRIFT_LIMIT_PCT,
                     "--design-sds", repr(SUITE_TARGET["sds_g"]), "--design-sd1", repr(SUITE_TARGET["sd1_g"]),
                     "--design-long-period", repr(SUITE_TARGET["long_period_s"]),
                     "--design-system", SUITE_DESIGN["system"].replace("_", "-"), "--seismic-class", SUITE_DESIGN["seismic_class"],
                     *live_loads(SUITE_GRAVITY), *beam_materials(SEISMIC_BEAMS))
    scaling = summary["spectrum_scaling"]
    print(f"suite rule {summary['statistic']['rule']}, scale factors {min(scaling['factors']):.3f} to {max(scaling['factors']):.3f}, "
          f"controlling period {scaling['controlling_period_s']:.3f} s")


def main():
    SEISMIC_MODEL.parent.mkdir(exist_ok=True)
    SEISMIC_MODEL.write_bytes((json.dumps(MODEL, indent=2) + "\n").encode())
    for axis, settings in COMPONENTS.items():
        SEISMIC_RECORDS[axis].write_bytes(ground_motion(*settings))
    report = solved(SEISMIC_RECORD, "analyze-ground-motion")
    peak = max(component["peak_ground_acceleration_m_s2"] for component in report["excitation"]["components"].values())
    print(f"peak ground acceleration {peak / GRAVITY_M_S2:.3f} g")
    build_suite()
    modal = solved(SPECTRUM_RECORD, "analyze-response-spectrum", "--drift-limit-pct", SUITE_DRIFT_LIMIT_PCT,
                   "--design-system", SUITE_DESIGN["system"].replace("_", "-"), "--seismic-class", SUITE_DESIGN["seismic_class"],
                   *live_loads(SPECTRUM_GRAVITY), *beam_materials(SEISMIC_BEAMS))
    print("response spectrum base shear " + ", ".join(f"{axis.upper()} {row['base_shear_n'] / 1000:.0f} kN"
                                                      for axis, row in modal["directions"].items()))
    GUST_RECORD.parent.mkdir(exist_ok=True)
    GUST_RECORD.write_bytes(wind_speed())
    gust = solved(GUST_HISTORY, "analyze-gust")
    excitation = gust["excitation"]
    print(f"turbulence intensity {excitation['turbulence_intensity']:.3f}, peak load factor {excitation['peak_load_factor']:.3f}, "
          f"{gust['steps_per_sample']} steps per sample")


if __name__ == "__main__":
    main()
