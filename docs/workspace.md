# Workspace walkthrough

Open the local workspace from the [quick start](../README.md#quick-start). It opens in your browser and reads cases from the directory supplied with `--root`.

The workspace is an application with a sidebar, a command palette (Ctrl K or ⌘ K) and light and dark themes. Start it with `windforma app` for a desktop window or `windforma workspace --root runs` for the browser. [Install and run](install.md) · [Frame analysis](frame-analysis.md) · [Time history analysis](time-history.md)

The force spectra and measured M5 coherence captures predate the 0.13.0 redesign because they need external measurement data. Their steps and numbers still apply.

## Open a solved example

To explore pressures immediately, download `windforma-tower.html` and open it in your browser. Both building surfaces and their source CSVs travel with the file. To prepare new cases or review structural loads, use the full workspace below. [Download the offline tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html)

Choose **Solved example** in the sidebar. The precomputed tower and neighboring building update the pressure preview as you switch views or change the pressure surface. Use **Diagnostics** to inspect the residuals and **Case files** to download solver data or the four-story structural loads CSV. The example starts without OpenFOAM and lives outside your saved cases.

![The Windforma home page with the sidebar, the solved example and quick-start cards](images/workspace-workbench.jpg)

The example was solved with OpenCFD OpenFOAM v2512 on the repository’s trapezoid geometry with one nearby building, a 45° wind bearing and 53,349 checked mesh cells. The case was screened for numerical quality and the exported nodal forces and couples were checked for force and moment conservation. Reproduce the case with the [surrounded-case acceptance script](../scripts/check-surrounded-case) and the geometry extra installed.

Open **Case files → Download offline pressure report** to share an interactive copy of any solved steady STL case, including one direction in a study. The HTML includes native pressure CSVs, source checks, the prescribed inflow, numerical screening and pressure resultants. [Share a pressure report](user-guide.md#share-a-pressure-report)

Choose **Project drift check** on a model comparison to assess each attachment and axis against the entered project limit. [Drift check walkthrough](building-response.md#check-a-project-drift-limit)

From a saved project model comparison, select **Download offline report** to share the selected chart, results for both axes and the original records. [Offline review and print](building-response.md#share-an-offline-comparison)

Choose **Building response** on the solved tower to compare the signed drift or displacement of any attachment under the 45° load. The time-step table shows where refinement changes the verification result. [Response guide and downloads](building-response.md)

For a solved project with passing screening, choose **Case results → Story loads** and calculate the simultaneous load vector. The **Building response model** form accepts your attachment masses, stiffness and load history. Results are saved with the case. [Project workflow and replay](building-response.md#verify-your-projects-response-in-the-workspace)

## Run the tower example

1. Start the workspace with the [OpenFOAM launcher](../README.md#run-a-case-with-openfoam). Open the solved example and choose **Run this example**. The form loads the reference wind of 20 m/s at 40 m, from 45°, and the two building surfaces. You can change the wind or choose **Isolated tower** to remove the western neighbor.
2. Choose **Create case**, then **Build OpenFOAM mesh**. When the check finishes, choose **Review checked mesh** to inspect the cell count and mesh quality. Choose **Run OpenFOAM** to solve.
3. Choose **Open case results**. Review numerical screening and surface pressures, then open **Story loads** and choose **Use four-story example schedule**. Windforma integrates pressures from this run at the example nodes. Download **Structural loads CSV** and the **Verification record JSON**.

If mesh generation is interrupted, choose **Duplicate to retry**. Windforma checks the original geometry and input fingerprints and prepares a new case. The first attempt and its logs stay in the original folder. When a checked mesh is available, the duplicate reuses it.

![Tower run setup showing the reference geometry, choice of surroundings, and editable inlet conditions](images/workspace-tower-setup.jpg)

## Watch a run while it works

Every mesh, solve and direction study shows a live panel on its page. Nothing in it is simulated. Each reading comes from the log files OpenFOAM writes as it works, and the page asks for new values about once a second.

![A direction study in progress with its progress ring, wind direction chips, OpenFOAM steps and live residual and force charts](images/workspace-run-monitor.jpg)

The capture shows the second of three wind directions of the tower example part-way through its solve.

| Part | What it shows | How to read it |
| --- | --- | --- |
| Progress ring | A percentage and the time left while OpenFOAM solves | Meshing and setup do not report how far they are, so the ring turns without a number until the solver starts |
| Steps | Each OpenFOAM step of this run, with the time every finished step took | A direction study adds one chip per wind direction |
| Residuals | How much the solution still changes from one iteration to the next, on a logarithmic axis | Lines that fall and then flatten mean the solver is settling |
| Along-wind force | The total force on the building in the wind direction at each iteration | A flat line means the load has stopped changing. The axis follows the latest 60 % of the iterations so the start-up swing does not hide the settled part |
| Mesh cells | The cell count after each refinement step during meshing | The count grows as the mesh is fitted to the building |
| Live pressure in the 3D view | The wall pressure OpenFOAM holds at a recent iteration, drawn on the building and its surroundings | A badge names the iteration and marks the picture as unconverged. See [Watch the pressure settle](#watch-the-pressure-settle) |
| Latest OpenFOAM output | The last ten lines of the active log | For readers who want the solver's own words |

The percentage counts work done. It does not measure convergence. The solver takes 90 % of the ring, counted as iterations against the configured maximum, and the steps after it share the last 10 %. In a direction study the ring covers all directions together. The time left comes from the pace of the latest 20 iterations. A direction study adds the average duration of its finished directions for each one still waiting, so it shows no estimate until the first direction is done. Numerical screening still decides whether a finished run passes.

A pill in the top bar follows the run from every other page and returns to it when selected. It keeps the outcome for 45 seconds after the run ends. If a step fails, the panel stops, marks the step it stopped at and keeps the reason on screen with a link to the failed run.

### Watch the pressure settle

![The tower and its neighbour coloured by pressure coefficient part-way through a solve, with a badge that names the iteration and says the pressure is not a result](images/workspace-live-pressure.jpg)

While a steady solve runs, the 3D view below the panel colours the building with the pressure at a recent iteration. The picture changes as the solution settles, about twenty times in a run. It is there to show early that the wind strikes the intended faces and that the solve is heading somewhere sensible. It is not a result.

| Question | Answer |
| --- | --- |
| Where do the values come from? | OpenFOAM writes the wall pressure of the building, and of the surroundings when the case has them, every `iterations / 20` iterations, rounded up. The page shows a sample only after the solver log confirms that iteration is complete |
| How are they converted? | Exactly as in the final map: the solver's kinematic pressure times the air density gives pascals, and dividing by the reference dynamic pressure gives C<sub>p</sub> |
| How do I know it is not final? | A badge on the view reads **Live preview** with the iteration, the colour scale carries the same iteration, and a saved image prints it in the caption. The automatic scale follows each sample, so early pictures can use a wider range |
| Does sampling change the answer? | No. Two single-process solves of the tower mesh, one with sampling and one without, wrote identical force and moment histories and identical residuals at every one of 400 iterations |
| What is kept? | Nothing. The samples are deleted when the run ends, whether it finished or failed, so case archives and exports contain the checked result only |
| What if the run fails? | The last picture stays on screen, relabelled **Preview stopped**, until you leave the page |

The comparison uses one processor because repeated two-processor runs of the tower were not identical to each other, with or without sampling. Their forces differed by up to a few parts in ten thousand in the early iterations and agreed to three parts in ten billion at the last one.

When the run ends the page reloads and the view shows the exported surface with its checked pressures, the face-by-face CSV rows and the numerical screening. Velocity and the flow around the building are still shown only after the solve. Time-accurate runs and empty-domain runs do not write samples. A rectangular case prepared with an earlier version solves as before and shows no live picture.

### See the flow domain before you run

Turn on **Flow domain** under **Layers** in the 3D view of a case. The view pulls back to show the box of air that OpenFOAM models around the building. Orange edges mark the inlet faces, and labels name the inlet and outlet. A wind that is oblique to the grid has two of each. The box is the outer boundary of the generated background mesh and its size is listed under **Reference wind**. By default it extends five building heights upstream, to each side and above the roof, and fifteen downstream.

![The flow domain drawn around the tower with the inlet edges highlighted](images/workspace-flow-domain.jpg)

## Import an STL scene

Choose **Create case**, then **Import STL**. Upload the target model and choose its source units. To include surrounding structures, upload a separate STL made in the same coordinate frame and units. Windforma keeps the originals and records the transform to its metre-scale coordinates.

![Mobile STL setup with fields for the target file, source units and surrounding buildings](images/workspace-setup-mobile.jpg)

## Inspect a solved case

Use the geometry views and **Surface Cp samples** to inspect the target and surrounding walls. Compare pressure using the shared colour range when both sets of samples are available. Open **Case inputs** to check the reference wind, model dimensions and mesh settings. Solver residuals, wall y+ and source files are available farther down the case page.

![Windforma showing pressure coefficients on a 53,349-cell target and surroundings case](images/workspace-results.jpg)

The desktop capture shows the repository's trapezoid example with a surrounding building and wind from 45°. Its steady OpenFOAM v2512 run used a checked 53,349-cell mesh. The displayed forces and pressure coefficients belong to this demonstration case.

### Locate the minimum or maximum surface Cp

Turn on **Surface Cp samples**, choose the target building or its surroundings, then select **Minimum Cp** or **Maximum Cp**. The ring follows the face as you change views. Select the same button again to clear it. **Source pressure CSV** opens the file for the selected surface. Data rows are counted from one after the header.

The viewer searches every exported face, including faces omitted from the drawing. Equal coefficients select the first matching data row. The extrema describe the spatial range in that pressure file. In the 45° steady example, the target minimum occurs near the roof at Z = 39.999 m. Row 102 of `building_pressure.csv` records Cp = −1.051 and gauge pressure = −257.54 Pa.

![The minimum surface Cp marked on the target tower, with gauge pressure, face centre coordinates and a source CSV link](images/workspace-pressure-face.jpg)

[View the mobile pressure inspector](images/workspace-pressure-face-mobile.jpg)

## Compare the effect of surroundings

Open **Compare STL cases** from the isolated case, select the case with surroundings, and choose **Effect of surroundings**. The comparison checks that target geometry and simulation settings match before reporting the changes in loads. Choose **Compare pressure taps** and upload one [tap coordinate table](../examples/geometry/trapezoid-taps.csv) for both cases. The table reports candidate-minus-baseline changes in Cp and Pa, and the wall distance in each mesh. The JSON records both case fingerprints and each matched wall location.

![Side-by-side OpenFOAM results for isolated and surrounded versions of the same 45° case](images/workspace-context-comparison.jpg)

In this example, the along-wind target force changed from 251.687 to 263.209 kN. The candidate included one neighbouring building, and both cases passed numerical screening. The comparison describes this geometry and wind direction.

## Calculate code wind pressures

Open **Wind design**, choose **Wall strips** or **Wall cladding**, and select the edition. Choose **Create wall cladding worksheet** to enter project inputs in the browser and calculate field and corner pressures, signed forces and the governing case. Download the input TOML, report JSON or pressure CSV. **Edit in form** restores the entered values from a guided calculation. [Wind design input and scope](wind-design.md)

Choose **Flat-roof uplift** for the KDS low-rise exterior-suction procedure. The plan shows panel footprints, edge strips and corners. **Inspect roof pressure coefficients** shows both internal cases. [Scope and signed example](wind-design.md#kds-flat-roof-uplift)

![Windforma showing the flat-roof plan, panel zones, governing uplift and forces](images/workspace-roof-uplift.jpg)

## Export structural loads

From a solved STL case, open **Story loads** and upload a contiguous story schedule with node coordinates. The [trapezoid example schedule](../examples/geometry/trapezoid-stories.csv) defines four attachment nodes. Check the conservation status, then download **Structural loads CSV** and the **Verification record JSON**. Apply the force and moment together at each node in your structural model.

![Structural export for four attachment nodes, with force and moment conservation verified](images/workspace-story-loads.jpg)

With the structural extra installed, choose **Verify in OpenSees** to compare all six forces and moments at each node and recover the support reaction. The solved example also includes a recorded check under **OpenSees verification**. [Independent structural import and tolerances](structural-import.md)

## Find governing winds by story

From **Wind direction studies**, choose **Explore the solved tower wind directions**. Expand a story to see the signed minimum and maximum for each of its three forces and three couples. Select a governing wind to open every node in that same load case. **Download this load case CSV** exports the simultaneous actions in N and N·m with the original node coordinates and load case ID.

For your own solved STL study, open **Structural loads by direction**, upload a story schedule, and choose **Calculate story loads**. The workspace reports the widest unsampled arc and the number of cases that passed numerical screening. The JSON records the governing bearings, values, source summary fingerprints and the SHA-256 of the full CSV. Ties select the smallest sampled bearing. Extrema describe the sampled mean pressures. A denser direction sweep can reveal other controlling winds.

![Signed story force and moment ranges from three OpenFOAM wind bearings](images/workspace-story-directions.jpg)

[Reproduce the three-wind tower study](validation.md#reproduce-the-sampled-story-envelopes)

## Review pressure-force diagnostics

Run the [force benchmark](validation.md#diagnose-fluctuation-bands-and-peak-duration) with `--save-diagnostics`. Open the solved case and choose **Pressure force diagnostics**. Use **Frequency range** to focus the spectrum and compare integrated power and signed peaks. The tables show model and reference values, including the number of complete peak blocks and any omitted tail samples. Download **Diagnostics JSON** for the full frequency bins and source fingerprints.

![Windforma workspace comparing OpenFOAM and measured pressure-force spectra](images/workspace-force-diagnostics.jpg)

## Compare experimental pressure results

Choose **Pressure validation** in the sidebar. Select the baseline, candidate and chart, then choose **Compare runs**. The workbench shows matched facade values, signed discrepancies, RMSE and numerical checks. Open **Compare model settings** to inspect turbulence models, transport schemes, roughness lengths and mesh identity. Export the selected pair as CSV or download the complete comparison JSON with fingerprints. Put a report from `compare-facade-means` in the workspace root as `facade-validation.json` to browse your own experiments. The bundled TPU report opens with an empty workspace. Open **Pressure tap validation** to inspect the observed and modeled means and signed errors by elevation and span.

![TPU T114_4 pressure validation workbench showing four measured facade means and two OpenFOAM runs](images/workspace-tpu-validation.jpg)

[Review the TPU benchmark evidence and replay commands](tpu-validation.md)

## Reproduce the captures

The browser acceptance script solves the example with and without surroundings in OpenFOAM and checks the live panel and the live pressure picture during the solve. The capture script opens the saved results and takes the desktop, mobile, comparison and structural export screenshots in a new directory, together with the frame, time history, design, wind record and validation pages.

```bash
python -m pip install '.[structural]' 'playwright==1.62.0'
python -m playwright install chromium
python scripts/check-workspace-browser.py runs/browser-acceptance
python scripts/capture-workspace.py runs/browser-acceptance/cases browser-stl-45 runs/workspace-images \
  --story-schedule examples/geometry/trapezoid-stories.csv --isolated-case browser-isolated-45
```

To run the mobile accessibility checks used in CI, install `axe-core@4.14.1` into a development directory and pass the path to its `axe.min.js` with `--axe` to the browser acceptance script. The script saves a JSON audit for each checked screen and verifies that the case section links move focus when activated with the keyboard.
