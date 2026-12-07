# From tower pressures to structural response

Open **Open solved example → Building response** in the Windforma workspace. Select **Global Y**, **roof · 38 m** and **Lateral displacement**, then choose **Show response**. Under the prescribed load, the top attachment moves 12.535 mm toward negative Y at 0.660 s. Change the quantity to **Node-to-node drift** to inspect the differential movement between the upper two attachments.

The saved example opens with the base Python installation. **Download time histories** exports all 801 times for each of four attachments and both bending planes. Each row contains the applied load factor, both signed displacements in metres and both dimensionless drift ratios. **Model inputs** gives the stiffness, masses and timing used to produce the curves. [Download all inputs and outputs](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-tower-response-v1.zip)

![Building response workspace showing the selectable axis, attachment node, signed time history and time-step comparison](images/tower-response-workspace.png)

## Verify your project's response in the workspace

Use a solved, top-level steady STL case with passing numerical screening. Install the structural extra in the Python environment that runs the workspace. Linux x86-64 with CPython 3.12 is exercised in CI.

1. Open **Case results → Story loads**. Upload the CSV containing the tributary intervals and attachment coordinates, then choose **Calculate story loads**. A conserved export supplies the simultaneous forces and couples to the model. The fixed-base reference requires the nodes to lie on a single vertical line at increasing elevations.
2. Under **Building response model**, enter Young's modulus in GPa, second moments about the global X and Y axes in m⁴, and a translational mass in metric tonnes for each named attachment. Enter first-mode damping as a percentage, the time to full load and the record duration in seconds, and the coarse step count. The refined calculation uses twice as many steps. The workspace carries forward valid entries when a field needs correction.
3. Choose **Calculate building response**. Inspect each axis and attachment. The plot and CSV retain the sign of the motion. The table shows both time steps, including results outside the tolerance. **Verification JSON** contains the input fingerprints and the limits used for every check.
4. Return to the case and open **Saved building responses** to revisit a calculation. Its bookmark opens the same immutable record after restarting Windforma with the same workspace root. A changed case summary is flagged on the saved result. Download the record, model, node schedule, simultaneous loads and time histories for your review.

![Project form with a 32 GPa beam, independent section inertias, load timing and four user-entered attachment masses](images/project-response-inputs.png)

For example, a 135° solved tower case used masses of 140, 145, 150 and 115 t, E = 32 GPa, Iₓ = 5.5 m⁴ and Iᵧ = 7.25 m⁴. The model used 1.5% first-mode damping and a 0.7 s ramp to full load over a 3.5 s record. With 700 coarse steps and 1,400 refined steps, the largest Y displacement at 38 m was **+10.117 mm at 0.770 s**. The positive sign means north in this model. All 11,208 CSV rows were reproduced from the same case and downloaded inputs using the CLI. These are results for a prescribed load and illustrative stiffness and masses.

![Project-specific Y displacement history for the 135-degree case, with modal frequencies, step comparison and input downloads](images/project-response-view.png)

To replay a project from its downloads, run the following in the download folder. Supply the original solved case directory. The web form supports up to 128 attachments and 64,000 attachment-time samples per axis. For larger models use the CLI.

```sh
windforma verify-building-response --case /path/to/solved-case \
  --loads story-loads.csv --schedule node-schedule.csv \
  --model response-model.json > replay.json
```

## Compare two structural models

Open a saved project response, choose **Edit a model copy**, adjust a model input and select **Calculate and compare**. The form starts with the original attachment masses, stiffness, damping and load timing. The calculation reuses the fingerprinted schedule and simultaneous nodal loads and checks their pressure sources. You can also choose any two saved records under **Case results → Saved building responses**. **Swap models** changes the reference for the percentage calculation.

The chart overlays the two OpenSees time histories for the selected attachment and axis. Switch between displacement and node-to-node drift. Each table entry keeps the sign and time of the sample with the greatest absolute value in its own record. Magnitude change is 100 × (|candidate peak| − |baseline peak|) / |baseline peak|. A zero baseline gives an undefined percentage, displayed as a dash and exported as JSON null. The comparison JSON includes both record digests, the models, first-mode frequencies, signed static displacements and every attachment's signed peak and time.

![Comparison of two saved models showing their changed section inertia, signed Y displacement and peaks at each attachment](images/response-model-comparison.png)

In the 135° project above, increasing Iₓ from 5.5 to 6.875 m⁴ increases the Y flexural rigidity by 25%. All other structural and load inputs were held fixed. Both records passed the independent cantilever verification.

| Quantity at the 38 m attachment or for the Y bending plane | Baseline | Candidate |
| --- | ---: | ---: |
| First Y frequency | 1.22907 Hz | 1.37415 Hz |
| Static Y displacement | +8.7783 mm | +7.0226 mm |
| Signed peak Y displacement | +10.1169 mm at 0.7700 s | +7.3080 mm at 0.7675 s |
| Signed peak drift from 25 to 38 m | +0.035780% at 0.7725 s | +0.025767% at 0.7850 s |

The static displacement falls by 20%, as expected from inverse flexural rigidity. The frequency increases by the square root of 1.25. Under this prescribed ramp, peak displacement magnitude falls by 27.76% and peak drift magnitude by 27.99%. The X bending plane uses Iᵧ and its response remains equal for these two runs.

**Comparison scope.** Quantitative changes require matching source fingerprints, case, node layout and loads, ramp, sample times, solver builds and verification tolerances. If those differ, or either calculation requires review, the page identifies the reason and retains links to the individual records. CSV files with different byte fingerprints count as different sources. The browser also indicates when the live project's solver summary differs from either archive.

For a solver-free replay, download **Verification JSON** from each individual result. Save the files as `baseline.json` and `candidate.json`, then run the following with the base Windforma installation. Exit code 0 indicates a matched comparison, 2 returns a comparison record with review reasons, and 1 indicates an invalid input.

```sh
windforma compare-building-responses baseline.json candidate.json > comparison.json
```

## Share an offline comparison

1. In **Compare building responses**, choose the axis, attachment and quantity. Select **Update comparison**, then **Download offline report**. Send the saved HTML file to your reviewer.
2. Open the file in a browser. The chart captures your selected view. **Global X** and **Global Y** list all attachments, static displacements, first-mode frequencies, signed peaks and peak times. Use the browser’s **Print** command for paper or PDF. The report and downloads work offline with JavaScript disabled.
3. Choose **Source records** and save **Baseline JSON**, **Candidate JSON** and **Comparison JSON**. Compare their contents with the archived model assumptions and input fingerprints. The two original JSON files contain the full time histories. Matching and verification gates also apply to HTML exports. A report with **Review required** lists the differences and includes the records for investigation.

The downloadable example uses the **45° tower** with Iₓ increased from 6 to 7.5 m⁴. Under the prescribed 0.5 s ramp, its signed roof Y peak changes from **−12.535 mm at 0.660 s** to **−9.390 mm at 0.620 s**. The peak magnitude falls by 25.09%. These results describe the illustrative model and applied loading. [Download the worked comparison](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-response-comparison.html)

To export another view from the same two records, use the base Windforma CLI. The default view shows the highest attachment’s Y displacement. The workspace also records a warning if the current case summary differs from the archived source at export.

```sh
windforma compare-building-responses baseline.json candidate.json --format html \
  --axis x --story middle --quantity drift > middle-x-drift.html
```

## Check a project drift limit

On the comparison page, choose **Project drift check**. Enter a positive **Drift limit (%)** from the project criteria, then choose **Check drift**. A limit of 1/500 is entered as `0.2` because 100/500 = 0.2%. The field starts empty. **Clear limit** removes the assessment. Changing the chart or swapping the records preserves the entered limit.

For each attachment interval, Windforma computes relative displacement divided by vertical spacing at each recorded time. The first interval starts at the fixed base. Each model and axis uses the signed sample with the largest magnitude. Utilization is **100 × |peak drift in percent| / limit in percent**. Equality meets the limit. Status uses the unrounded values. The cards show the governing interval, axis, signed drift, sample time and number of component checks above the limit. **View candidate governing history** opens its trace alongside the baseline. When several intervals tie, the card reports the tie count and opens the first maximum in X-then-Y, ascending-elevation order.

The 45° worked report uses **0.04%** as an illustrative criterion. The 25–38 m interval governs in Y for both models. The baseline reaches **−0.044864% at 0.660 s** and uses **112.16%** of the limit. Increasing Iₓ from 6 to 7.5 m⁴ gives **−0.033588% at 0.620 s** and **83.97%** utilization. One of eight component checks exceeds the example limit in the baseline. All eight in the candidate meet it.

![Project drift check comparing the governing Y drift and utilization of all eight component checks](images/project-drift-check.png)

The check applies separately to X and Y for the selected simultaneous load case and its prescribed timing. A project engineer supplies the applicable serviceability limit, load combination and analysis assumptions. Classification against KDS or ASCE provisions requires identifying the applicable project criteria. A comparison that requires verification review retains the entered limit and records its assessment as `not_evaluated`.

Download the comparison JSON or offline HTML to keep the criterion and all per-component results. The JSON adds a `drift_check` object only when you supply a limit. From the report’s **Source records**, save the two original JSON files and run the following to reproduce the worked HTML.

```sh
windforma compare-building-responses baseline.json candidate.json \
  --drift-limit-pct 0.04 --format html > report.html
```

For an automated candidate acceptance check, the command below writes the comparison JSON, including any exceedances. Exit status 0 means the records are comparable and the candidate meets the limit. Status 2 indicates a comparison requiring review or an exceeded candidate limit. Status 1 indicates invalid records or a rejected limit. Without the acceptance flag, comparable records return 0 and retain the engineering result in the output.

```sh
windforma compare-building-responses baseline.json candidate.json \
  --drift-limit-pct 0.04 --require-candidate-within-limit > comparison.json
```

## What drives the motion

The source is the screened 45° steady OpenFOAM case for a 40 m tower and a neighbouring building. Windforma reintegrates its 205 native pressure faces, checks the original face table and verifies the 24 signed nodal force and moment components against the exported load case. All nodes receive the same time multiplier. It rises linearly from zero to one over 0.5 s and stays at one through 4 s. This prescribed excitation makes the structural calculation reproducible. It represents applied mean pressures with an illustrative onset time. A gust response requires a time-resolved load input. [Pressure transfer and source checks](structural-import.md)

| Model input | Value |
| --- | --- |
| Base and axes | Fixed at (2.5, −1.5, 0) m. Global X east, Y north, Z up |
| Attachment elevations | 5, 15, 25 and 38 m |
| Translational lumped masses | 150, 150, 150 and 120 tonnes from bottom to top |
| Young's modulus | 30 GPa |
| Second moments of area | 8 m⁴ about Y for X bending, 6 m⁴ about X for Y bending |
| Damping | 2% of critical in the first mode of each plane, mass-proportional |
| Initial state | Zero displacement and velocity |

The linear model has a massless prismatic beam, four translational masses per plane and free rotations at the attachments. Global X bending uses signed Fx and My. Global Y bending uses Fy and −Mx. The pressure transfer includes Fz and Mz, while the response calculation covers two uncoupled lateral bending planes. Stiffness and masses are example inputs. Torsional response, second-order effects, measured building performance and code compliance require separate evidence.

## Independent calculations

The analytical solution uses the Euler–Bernoulli cantilever displacement at height h due to a point force at height a. With l = min(h, a) and H = max(h, a), its flexibility is l²(3H − l)/(6EI). For a point couple it is h²/(2EI) below the load, and a(2h − a)/(2EI) above it. Summing both contributions gives the signed static displacements. The eigenvalues of the mass-weighted force flexibility matrix are the inverse squared circular frequencies. The calculation superposes all four modes with their exact damped response to the prescribed ramp and hold.

OpenSees independently forms elastic beam-column elements, assembles the masses, solves for its own eigenfrequencies and calculates static deflection. Its transient run uses Newmark average acceleration (γ = 0.5, β = 0.25). The verifier checks the applied OpenSees load multiplier at every increment. At each time, drift equals the difference in adjacent displacements divided by their attachment separation. The four denominators are 5, 10, 10 and 13 m. Applying these values to a floor-drift design check requires the actual floor and diaphragm elevations.

| Result | Global X | Global Y |
| --- | ---: | ---: |
| First bending frequency, either method | 1.41273 Hz | 1.22346 Hz |
| Static top attachment displacement | −6.157 mm | −8.569 mm |
| Largest signed top displacement, OpenSees | −8.267 mm at 0.610 s | −12.535 mm at 0.660 s |
| Largest signed 25–38 m drift, OpenSees | −0.029153% at 0.610 s | −0.044864% at 0.660 s |
| Largest displacement difference at any attachment, 0.010 s step | 0.02538 mm | 0.04030 mm |
| Largest displacement difference at any attachment, 0.005 s step | 0.00655 mm | 0.01074 mm |

![Top attachment Y displacement from both methods and signed peak drift at each attachment in X and Y](images/tower-response-verification.png)

The frequency tolerance is one part per million for every mode. Static displacement uses a relative tolerance of 10⁻⁷ plus 10⁻⁹ m. Each transient trace must stay within 0.5% of **that attachment's** maximum absolute analytical response plus 10⁻⁹ m for displacement or 10⁻¹⁰ for drift ratio. At 0.010 s the Y displacement and drift exceed their limits. At 0.005 s both planes pass at every attachment. The reported pass uses the fine step and retains the coarse-step errors for review.

## Reproduce the verification

To inspect the saved result, install the release wheel and run `windforma workspace --root runs`. For a fresh solve, install the structural extra in a Linux x86-64 CPython 3.12 environment. From the directory containing the release wheel, run the following commands. [Release files](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.12.0)

```sh
python -m pip install './windforma-0.12.0-py3-none-any.whl[structural]'
windforma verify-building-response > result.json
windforma verify-building-response --format history-csv > response-history.csv
```

To rerun the downloaded data or substitute a verified case, enter the extracted `tower-response-v1` directory and supply the four inputs explicitly. Use `--load-case NAME` to select a complete simultaneous load case from a multi-direction structural export. Each attachment must lie on the same vertical line. Each story ID needs one positive mass in the model.

```sh
windforma verify-building-response --case . --loads story-loads.csv \
  --schedule trapezoid-stories.csv --model response-model.json > replay.json
```

The JSON records both methods, both time steps, signed histories, modal frequencies, solver version and SHA-256 digests for the pressure sources, case inputs, schedule, loads and structural model. The CLI returns zero when the fine-step and static/modal checks pass, 2 for a completed response outside tolerance, and 1 for invalid inputs or unavailable dependencies.
