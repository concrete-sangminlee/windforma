---
title: Time history analysis
---

# Earthquake and gust time histories

A time history follows a building through an event, step by step. Windforma shakes a rigid-floor OpenSees moment frame with a recorded ground acceleration, or lets verified CFD story loads rise and fall with a wind speed record. Every run is solved three ways and reports how closely they agree.

**Scope.** The frame is linear elastic. Use the result to understand elastic dynamic response and to compare design options. It is not a nonlinear seismic assessment or a code wind-load procedure. [Assumptions and limits](#assumptions-and-limits)

![A ten-story frame in a synthetic earthquake with its drift profile and verification status](images/workspace-time-history.jpg)

## Run your first earthquake in the workspace

1. Start the workspace with `windforma app` or `windforma workspace --root runs`, then choose **Time history** in the sidebar.
2. Choose **Open the solved example** to see a finished ten-story analysis, or stay on the form.
3. Leave the defaults and choose **Run time history**. A 24 s record of a ten-story frame takes a few seconds.
4. Read **What the result says**, then press play in the 3D view. Click any history chart to move the building to that instant.

![The four-step earthquake form: building, frame, ground motion, damping and check](images/workspace-time-history-setup.jpg)

The form has four steps.

| Step | What you enter | Plain meaning |
| --- | --- | --- |
| 1 · Building | Stories, story height, mass of each floor | The mass is everything that moves with the floor: slab, beams, finishes, walls and the part of the live load your code counts for earthquakes |
| 2 · Frame | Bays and bay widths in X and Y, column and beam sizes, Young's modulus | Columns stand at every grid crossing. Concrete is close to 30 GPa and steel to 200 GPa |
| 3 · Ground motion | The built-in sample or your own records, and a scale factor per direction | A scale factor multiplies the record. Clear it to leave that direction out |
| 4 · Damping and check | Damping in percent of critical, optional story drift limit | 5 % is the usual assumption for concrete frames in earthquakes and 2 % for steel |

### Ground motion files

| Format | Requirements |
| --- | --- |
| PEER NGA `.AT2` | A header that states acceleration `IN UNITS OF G`, then `NPTS= n, DT= dt` (or the older `n dt NPTS, DT` line) and the values |
| CSV | A `time_s` column and exactly one of `acceleration_g` or `acceleration_m_s2`, at equal time steps |

Both directions must share one time step and length. A file can hold up to 60,000 samples and 8 MiB.

The built-in sample is synthetic: filtered noise with a Clough–Penzien spectrum and a rise, strong phase and decay, scaled to 0.25 g along X and 0.18 g along Y. It demonstrates the workflow and is not a design motion. Rebuild it with `python scripts/build-time-history-examples.py`.

## What the result contains

| Result | Meaning |
| --- | --- |
| Peak roof displacement | Largest movement of the roof mass centre. For earthquakes it is relative to the ground |
| Peak story drift | Largest difference between two neighbouring floors divided by the story height, taken at the plan edge so floor rotation counts |
| Peak base shear | Largest total horizontal force in the first-story columns, also given as a share of the building weight |
| Peak roof acceleration | Absolute acceleration for earthquakes (ground plus structure). In milli-g for wind, the quantity comfort criteria limit |
| Story table | Peak displacement, drift, acceleration and story shear for every story and direction |
| Response spectrum | Peak pseudo-acceleration of a simple oscillator for 80 logarithmically spaced periods from 0.05 s to 6 s at the model damping, with the first mode marked. The periods are stated to six significant figures, so every computer evaluates the same values |
| Drift check | Each story against the limit you entered, with the governing story |

Tables show magnitudes. The analysis record keeps the sign and time of every peak.

## Gust time history from CFD story loads

Gust loading starts from a [frame analysis](frame-analysis.md) of a solved case. Open the saved frame analysis, find **Gust time history**, choose the built-in sample or upload a CSV with `time_s` and `along_wind_m_s` columns, and choose **Run gust time history**.

Every story load is multiplied by (U / Ū)², the squared ratio of the wind speed to the record mean. The record mean therefore reproduces the CFD loads, and the analysis starts from static equilibrium under the first sample. Results add the mean, standard deviation and peak of the roof displacement.

![Wind speed, base shear and roof acceleration histories of the tower in gusting wind](images/workspace-gust-history.jpg)

The built-in wind record is synthetic: a von Kármán spectrum with a 20 m/s mean, 120 m length scale and about 15 % turbulence intensity over three minutes. Use a measured record or a longer synthetic one for study work. [Inspect a wind record](wind-record.md)

## How each run is verified

| Check | Passes when |
| --- | --- |
| Support reactions and story shear | Reactions balance a reference lateral load and every story's column shears equal the load above |
| Rigid floors | Every column top follows its floor within 1 × 10⁻⁹ |
| Reciprocity | The floor flexibility matrix is symmetric within 1 × 10⁻⁹ |
| Vibration modes | OpenSees frequencies match the condensed floor model within 1 × 10⁻⁶ |
| Solver agreement | The OpenSees Newmark history matches an independent NumPy Newmark solution of the condensed floor model at every step within 1 × 10⁻⁶ |
| Time step accuracy | Peak displacements and drifts match the exact solution for a record that varies linearly between samples within 2 % |

The first five checks show that the two programs solve the same equations. The last check is different: it compares the numerical method with the exact modal solution, so a time step that is too coarse fails even though both solvers agree. The analysis step is chosen automatically at 25 steps per period of the mode that brings the effective mass to 90 %, then checked.

A record is marked verified only when every check passes. The workspace shows a warning above the results when the time step check fails.

## Command line

The workspace runs the same commands and stores their output unchanged, so a saved analysis and a command-line run with the same inputs are byte-identical on the same computer. Between computers the last digits can differ, because processors and linear algebra libraries round differently; every analysis repeats its verification checks wherever it runs.

```sh
windforma analyze-ground-motion \
  --model building.json \
  --record-x RSN6_H1.AT2 --record-y RSN6_H2.AT2 \
  --drift-limit-pct 1.5 > time-history.json
```

```sh
windforma analyze-gust \
  --case runs/my-tower --loads story-loads.csv \
  --schedule node-schedule.csv --model frame-model.json \
  --wind wind-speed.csv > gust-history.json
```

Run either command without arguments to reproduce the bundled example. Add `--format history-csv` for floor displacement and drift histories, or `--require-within-limit` to exit with status 2 when a story exceeds the drift limit. Both need the structural extra: `python -m pip install 'windforma[structural]'`.

The building model for `analyze-ground-motion` is version 1 JSON:

```json
{
  "schema_version": 1,
  "story_heights_m": [4.0, 4.0, 4.0],
  "story_mass_kg": [220000, 220000, 180000],
  "column_lines_x_m": [-6.0, 0.0, 6.0],
  "column_lines_y_m": [-6.5, 0.0, 6.5],
  "youngs_modulus_pa": 30000000000.0,
  "poisson_ratio": 0.2,
  "column_width_x_m": 0.7,
  "column_depth_y_m": 0.7,
  "beam_width_m": 0.4,
  "beam_depth_m": 0.7,
  "damping_ratio": 0.05,
  "modes": 9,
  "record_scale": {"x": 1.0, "y": 1.0},
  "steps_per_sample": null
}
```

Set `steps_per_sample` to a whole number to override the automatic time step. The time step check still applies.

## Assumptions and limits

| Topic | What the model does |
| --- | --- |
| Material | Linear elastic members. No yielding, cracking or hysteresis, so results hold only while the structure stays elastic |
| Floors and supports | Rigid diaphragms with three degrees of freedom per floor (two translations and rotation), fixed column bases |
| Gravity | No gravity load and no second-order (P-Δ) effects |
| Damping | Rayleigh damping equal to the entered ratio at the first period T₁ and at T₁ / 5. Modes between those periods have slightly less damping |
| Ground motion | The same horizontal acceleration under every column. No vertical motion and no soil–structure interaction |
| Start of the record | Both solvers start at rest with zero acceleration. A record that begins with a large acceleration is caught by the time step check |
| Gust loading | Quasi-steady and fully correlated: all floors gust together. This overstates along-wind gust loads on a large building. Vortex shedding, across-wind and torsional buffeting and aerodynamic damping are not modelled |
| Design use | One record is not a design check. Codes ask for several records selected and scaled to the site spectrum, combined with gravity loads. Gust results do not replace a code gust factor or a wind tunnel study |

Stored histories keep at most 30,000 floor samples per analysis. Peaks are always taken from every analysis step.
