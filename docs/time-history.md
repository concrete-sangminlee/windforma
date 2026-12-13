---
title: Time history analysis
---

# Earthquake and gust time histories

A time history follows a building through an event, step by step. Windforma shakes a rigid-floor OpenSees moment frame with a recorded ground acceleration, or lets verified CFD story loads rise and fall with a wind speed record. Every run is solved three ways and reports how closely they agree.

**Scope.** The frame is linear elastic. An earthquake run can carry the weight of the building on its columns, the P-Δ effect. Use the result to understand elastic dynamic response and to compare design options. It is not a nonlinear seismic assessment or a code wind-load procedure. [Assumptions and limits](#assumptions-and-limits)

![A ten-story frame in a synthetic earthquake with its drift profile and verification status](images/workspace-time-history.jpg)

## Run your first earthquake in the workspace

1. Start the workspace with `windforma app` or `windforma workspace --root runs`, then choose **Time history** in the sidebar.
2. Choose **Open the solved example** to see a finished ten-story analysis, or stay on the form.
3. Leave the defaults and choose **Run time history**. A 24 s record of a ten-story frame takes a few seconds. A sheet names the step OpenSees is working on and counts the time steps of the analysis as they are solved.
4. Read **What the result says**, then press play in the 3D view. Click any history chart to move the building to that instant.

![The four-step earthquake form: building, frame, ground motion, then damping, gravity and check](images/workspace-time-history-setup.jpg)

The form has four steps.

| Step | What you enter | Plain meaning |
| --- | --- | --- |
| 1 · Building | Stories, story height, mass of each floor | The mass is everything that moves with the floor: slab, beams, finishes, walls and the part of the live load your code counts for earthquakes |
| 2 · Frame | Bays and bay widths in X and Y, column and beam sizes, Young's modulus | Columns stand at every grid crossing. Concrete is close to 30 GPa and steel to 200 GPa |
| 3 · Ground motion | The built-in sample or your own records, and a scale factor per direction | A scale factor multiplies the record. Clear it to leave that direction out |
| 4 · Damping, gravity and check | Damping in percent of critical, whether the weight of the building acts on the columns, optional story drift limit | 5 % is the usual assumption for concrete frames in earthquakes and 2 % for steel. [Gravity and the P-Δ effect](#gravity-and-the-p-δ-effect) is included unless you leave it out |

### Ground motion files

| Format | Requirements |
| --- | --- |
| PEER NGA `.AT2` | A header that states acceleration `IN UNITS OF G`, then `NPTS= n, DT= dt` (or the older `n dt NPTS, DT` line) and the values |
| CSV | A `time_s` column and exactly one of `acceleration_g` or `acceleration_m_s2`, at equal time steps |

Both directions must share one time step and length. A file can hold up to 60,000 samples and 8 MiB.

The built-in sample is synthetic: filtered noise with a Clough–Penzien spectrum and a rise, strong phase and decay, scaled to 0.25 g along X and 0.18 g along Y. It demonstrates the workflow and is not a design motion. Rebuild it with `python scripts/build-time-history-examples.py`.

## Scale a record to a design spectrum

A design spectrum states how strongly the ground at a site can shake buildings of each natural period. Design codes ask for records that are at least as strong as that spectrum around the period of the building. Open **Scale to a design spectrum** in step 3, enter the three values of the spectrum from your code or site hazard report, and Windforma finds the factor for you.

| Input | Meaning |
| --- | --- |
| S<sub>DS</sub> (g) | Design spectral acceleration at short periods |
| S<sub>D1</sub> (g) | Design spectral acceleration at a period of 1 s |
| T<sub>L</sub> (s) | Period beyond which the spectrum falls with 1/T². ASCE 7 maps it by region; KDS 41 17 00:2022 fixes it at 5 s |
| Range start and end | The period range that is checked, as multiples of the building period. Defaults: 0.2 and 1.5 |
| Required level (%) | How much of the design spectrum the record must reach in that range. Default: 100 |

The design spectrum is the two-parameter spectrum of ASCE 7-10 §11.4.5, ASCE 7-16 §11.4.6 and KDS 41 17 00:2022 §4.2.1 at 5 % damping, with T₀ = 0.2 S<sub>D1</sub>/S<sub>DS</sub> and T<sub>S</sub> = S<sub>D1</sub>/S<sub>DS</sub>:

| Period | Spectral acceleration |
| --- | --- |
| T < T₀ | S<sub>DS</sub> (0.4 + 0.6 T / T₀) |
| T₀ ≤ T ≤ T<sub>S</sub> | S<sub>DS</sub> |
| T<sub>S</sub> < T ≤ T<sub>L</sub> | S<sub>D1</sub> / T |
| T > T<sub>L</sub> | S<sub>D1</sub> T<sub>L</sub> / T² |

**How the factor is found.** Windforma computes the 5 %-damped pseudo-acceleration spectrum of the record on at least 100 periods per decade (at least 25 in all) across the range. The spectrum is evaluated between the samples of the record as described under [What the result contains](#what-the-result-contains). With two directions it combines the two spectra as the square root of the sum of their squares (SRSS). The scale factor is the largest ratio of the required level to that spectrum, so the scaled record touches the required level at one period, the controlling period, and lies above it everywhere else in the range. One factor multiplies both directions, on top of the scale factors you entered.

**Which period.** The building period of a direction is the period of the vibration mode that moves the most mass in that direction. The range runs from the range start times the shorter of the two building periods to the range end times the longer one.

**How it is checked.** An independent Newmark oscillator is run at the controlling period with the scaled record. The run is marked verified only if its peak lies within 1 % of the required level. The frame is linear, so every response of the scaled analysis is the unscaled response times the factor.

![The scaled record spectrum against the design spectrum with the scaling range marked](images/workspace-time-history-scaling.jpg)

### Values in design codes

Every code below applies its rule to the average spectrum of a suite of records, not to one record. Windforma scales each record on its own, which is stricter: when every record of a suite is scaled this way, their average meets the same level.

| Code | Period range | Level for amplitude-scaled records | Records |
| --- | --- | --- | --- |
| ASCE 7-10 §16.1.3 | 0.2 T to 1.5 T | 100 % of the design spectrum. One direction: the 5 % spectrum. Two directions: the SRSS spectrum | At least 3 |
| KDS 41 17 00:2022 §7.3.4.1 | 0.2 T to 1.5 T | One direction: 90 %. Two directions: 117 % (1.3 × 90 %) on the SRSS spectrum | At least 3. Design for the largest response with 3 records; the average may be used with 7 or more |
| ASCE 7-16 §16.2 | From at most 0.2 times the shortest first-mode period to at least 2.0 times the longest | 90 % of the MCE<sub>R</sub> target on the maximum-direction spectrum | At least 11 |

These values were read from ASCE 7-10, an unofficial scan of ASCE 7-16 and the October 2022 edition of KDS 41 17 00. ASCE 7-22 was not checked. Confirm the range, level and number of records in the edition you design to.

Limits of the scaling:

- It does not select records, average a suite or modify the frequency content of a record (spectral matching). The linear procedure of ASCE 7-16 §12.9.2 requires spectrally matched records, which amplitude scaling does not provide.
- Two directions are combined by SRSS. The maximum-direction spectrum of ASCE 7-16 is not computed, and its requirement that the range covers the modes with 90 % of the mass is not checked.
- KDS 41 17 00 asks for each pair of records to be analysed twice with the two components exchanged. Run a second analysis with the files swapped.
- The range must lie between 0.02 s and 10 s and the factor between 0.05 and 20. A factor outside those limits usually points to a unit error or an unsuitable record.

## Gravity and the P-Δ effect

When a floor sways, the weight above it no longer sits straight over the columns. The weight P, moved sideways by the story drift Δ, pushes the story further over with a moment P × Δ. A frame that carries its weight is therefore softer than the same frame without it: periods lengthen, drifts grow and the columns carry more shear. Engineers call this the P-Δ effect.

The earthquake form includes it by default. Choose **Leave out** under **Weight of the building (P-Δ)** for a first-order run.

| Input | Meaning |
| --- | --- |
| Weight of the building (P-Δ) | **Include** lets the weight of every floor act on the columns. **Leave out** runs the frame without gravity |
| Gravity load (× floor weight) | The weight of a floor is its mass times 9.80665 m/s². Enter a factor other than 1 when your gravity load combination differs from the mass that moves in an earthquake |

**What the model does.** The weight of each floor is shared among the column lines by tributary plan area: a line carries the floor strip that reaches halfway to its neighbours. At every column line a pin-ended strut carries that weight down to the ground through the OpenSees `PDelta` transformation, and the rigid floors tie the struts to the frame. The beams and columns of the frame keep the first-order `Linear` transformation. The axial force in a strut is the weight above it and does not change during the record, so the model stays linear and the exact-solution check still applies.

**The independent solution.** The weight P above a story of height h removes the stiffness P / h from the sway of that story. With the share s<sub>j</sub> of the weight on column line j at plan offset (ξ<sub>j</sub>, η<sub>j</sub>) from the mass centre, the story block of the geometric stiffness for the relative motion (u<sub>x</sub>, u<sub>y</sub>, θ<sub>z</sub>) of its two floors is

```text
         P        |  1     0     −η_j        |
K_G  =  ---  Σ s_j|  0     1      ξ_j        |
         h    j   | −η_j   ξ_j   ξ_j² + η_j² |
```

Windforma assembles these blocks in NumPy, subtracts them from the condensed elastic floor stiffness and solves K − K<sub>G</sub> with the same independent Newmark and exact modal solutions as a first-order run. The torsional term is included, so a frame with uneven column lines is covered.

**Stability coefficient.** For each story and direction the result lists θ = P Δ / (V h): the weight above the story times its first-order drift, divided by the story shear times the story height. The drift and shear come from lateral forces in proportion to floor mass times height, applied to the frame without gravity. This is the stability coefficient of ASCE 7-16 §12.8.7, in which the deflection amplification factor and the importance factor cancel for an elastic analysis.

| θ | Reading |
| --- | --- |
| At most 0.10 | ASCE 7-16 lets P-Δ be left out. Including it changes the result only slightly |
| Above 0.10 | P-Δ must be considered, as this analysis does. ASCE 7-16 also caps θ at 0.5 / (β C<sub>d</sub>), never more than 0.25, which depends on the structural system and is not checked here |
| Above 0.25 | Above the highest value ASCE 7-16 accepts for any system. Stiffen the frame |

The limits were taken from ASCE 7-16. KDS 41 17 00 and other codes use a coefficient of the same form; confirm the limits in the edition you design to.

![The gravity section of the ten-story example: gravity load, period with and without P-Δ, and the stability coefficient of every story](images/workspace-time-history-gravity.jpg)

The result also states the first period with and without P-Δ and the factor on the gravity load at which the frame would buckle sideways. A run stops with a message when the entered gravity load reaches that factor. In the bundled ten-story example the first period grows from 1.365 s to 1.378 s (0.9 %), the largest θ is 0.023 and the frame would buckle at 50 times its weight.

**What changes in the results.** Displacements, drifts and accelerations are those of the softened frame. Story shear is the force the columns of the frame carry, so it includes the P-Δ shear P Δ / h of the weight above. The overturning moment includes the moment of the floor weights about their displaced positions.

Limits of the P-Δ model:

- Only the sway of whole stories is covered. Bowing of a member between its ends (P-δ) is not.
- The weight on each column line stays constant. The change of column axial force from overturning is not fed back into the stiffness. In a pure sway it cancels over a story.
- Gravity does not bend the beams or shorten the columns, so member forces from gravity itself are not part of the result.
- Vertical ground motion is not included.
- The gust time history and the static frame analysis remain first-order.

## What the result contains

| Result | Meaning |
| --- | --- |
| Peak roof displacement | Largest movement of the roof mass centre. For earthquakes it is relative to the ground |
| Peak story drift | Largest difference between two neighbouring floors divided by the story height, taken at the plan edge so floor rotation counts |
| Peak base shear | Largest total horizontal force in the first-story columns, also given as a share of the building weight |
| Peak roof acceleration | Absolute acceleration for earthquakes (ground plus structure). In milli-g for wind, the quantity comfort criteria limit |
| Story table | Peak displacement, drift, acceleration and story shear for every story and direction |
| Response spectrum | Peak pseudo-acceleration of a simple oscillator for 80 logarithmically spaced periods from 0.05 s to 6 s at the model damping, with the first mode marked. The periods are stated to six significant figures, so every computer evaluates the same values. The exact response to a record that varies linearly between samples is evaluated at 40 or more instants per oscillator period, so a peak between two samples is not missed. A record that would need more than 480,000 evaluation steps is evaluated more coarsely, and the analysis record states the value used as `points_per_shortest_period` |
| Design spectrum scaling | When requested: the scale factor, the controlling period, the building period of each direction, and the scaled record spectrum against the design spectrum |
| Gravity and sway stability | When P-Δ is included: the gravity load on the columns, the first period with and without it, the stability coefficient θ of every story and direction, and the factor on the gravity load at which the frame would buckle sideways |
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
| Vibration modes | OpenSees frequencies match the condensed floor model within 1 × 10⁻⁶. With P-Δ this holds for the frame without gravity and for the frame under gravity |
| Gravity (P-Δ) | Only when P-Δ is included: under gravity and a reference lateral load, the floor displacements and the story shears carried by the frame columns in OpenSees match the independent geometric stiffness within 1 × 10⁻⁶ |
| Solver agreement | The OpenSees Newmark history matches an independent NumPy Newmark solution of the condensed floor model at every step within 1 × 10⁻⁶. A floor motion that stays below 1 × 10⁻⁹ m or 1 × 10⁻¹⁰ rad, such as the rotation of a symmetric frame, must agree within that floor and is left out of the reported relative difference |
| Time step accuracy | Peak displacements and drifts match the exact solution for a record that varies linearly between samples within 2 % |
| Spectrum scaling | Only when a design spectrum is entered: an independent Newmark oscillator at the controlling period reaches the required level within 1 % |

The checks down to solver agreement show that the two programs solve the same equations. The time step check is different: it compares the numerical method with the exact modal solution, so a time step that is too coarse fails even though both solvers agree. The analysis step is chosen automatically at 25 steps per period of the mode that brings the effective mass to 90 %, then checked.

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

To scale the records to a design spectrum, add the three values of the spectrum. The range and level are optional and default to 0.2 to 1.5 times the building period and a ratio of 1:

```sh
windforma analyze-ground-motion \
  --model building.json \
  --record-x RSN6_H1.AT2 --record-y RSN6_H2.AT2 \
  --design-sds 0.5 --design-sd1 0.3 --design-long-period 5 \
  --scaling-range 0.2 1.5 --scaling-ratio 1.17 > time-history.json
```

The record then holds a `spectrum_scaling` object with the target, the period range, the factor, the controlling period and both spectra, and each component lists its total scale.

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
  "p_delta_gravity_factor": 1.0,
  "modes": 9,
  "record_scale": {"x": 1.0, "y": 1.0},
  "steps_per_sample": null
}
```

`p_delta_gravity_factor` is optional. It puts that multiple of every floor weight on the columns as described under [Gravity and the P-Δ effect](#gravity-and-the-p-δ-effect); leave the field out for a first-order analysis. The record then holds a `p_delta` object with the floor loads, the share of each column line, the first-order periods, the stability coefficient of every story and the buckling factor.

Set `steps_per_sample` to a whole number to override the automatic time step. The time step check still applies.

### Follow a long run from a script

Set `WINDFORMA_PROGRESS=1` to receive a line on standard error when each stage starts, and about 200 more spread over the transient analysis. The workspace reads the same lines to draw its progress sheet. The result on standard output is byte-identical with and without the variable.

```text
windforma-progress {"stage": "model"}
windforma-progress {"stage": "transient", "done": 1200, "total": 2400}
windforma-progress {"stage": "report"}
```

Stages are `model`, `gravity` when P-Δ is included, `scaling` when a design spectrum is given, `transfer` for a gust analysis, `transient`, `newmark`, `exact`, `spectrum` and `report`. The workspace gives the transient stage 85 % of its ring, close to its measured share of the run time in the bundled two-direction example, and shares the rest between the checks that follow. The ring estimates work done. No result depends on it.

## Assumptions and limits

| Topic | What the model does |
| --- | --- |
| Material | Linear elastic members. No yielding, cracking or hysteresis, so results hold only while the structure stays elastic |
| Floors and supports | Rigid diaphragms with three degrees of freedom per floor (two translations and rotation), fixed column bases |
| Gravity | An earthquake run includes the linearised story P-Δ effect of the floor weights unless it is left out. Member bowing (P-δ) and member forces from gravity itself are not modelled. Gust runs carry no gravity |
| Damping | Rayleigh damping equal to the entered ratio at the first period T₁ and at T₁ / 5. Modes between those periods have slightly less damping |
| Ground motion | The same horizontal acceleration under every column. No vertical motion and no soil–structure interaction |
| Start of the record | Both solvers start at rest with zero acceleration. A record that begins with a large acceleration is caught by the time step check |
| Gust loading | Quasi-steady and fully correlated: all floors gust together. This overstates along-wind gust loads on a large building. Vortex shedding, across-wind and torsional buffeting and aerodynamic damping are not modelled |
| Design use | One record is not a design check, scaled or not. Codes ask for several records selected for the site and scaled to its spectrum, combined with gravity loads. Gust results do not replace a code gust factor or a wind tunnel study |

Stored histories keep at most 30,000 floor samples per analysis. Peaks are always taken from every analysis step.
