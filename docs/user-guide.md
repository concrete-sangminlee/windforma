# Windforma user guide

**Version 0.13.0 · Engineering preview**

Windforma helps wind engineers find the pressures on a building and structural engineers recover the forces and moments those pressures apply at floor nodes. Start with the saved 40 m tower to learn how to trace a result to its source. Then run the same workflow with your own geometry.

For a screen-by-screen look before installing, explore the tower pressures, structural response and design worksheets. [Visual tour](gallery.md)

| What do you want to do? | Where to start | What you need |
| --- | --- | --- |
| Find a pressure on the solved tower | [Offline tower viewer](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html) | A browser with JavaScript |
| Review solved results, export the example loads, or calculate code pressures | [Local workspace](#start-the-local-workspace) | Python 3.11+ and the release wheel |
| Check a drift limit and locate the governing node | [Project drift check](building-response.md#check-a-project-drift-limit) | Two comparable saved models and a project limit in percent |
| Review and print two response models | [Worked offline report](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-response-comparison.html) · [How to export](building-response.md#share-an-offline-comparison) | A browser for viewing and printing |
| Calculate signed displacement and drift for your own solved case | [Project response walkthrough](building-response.md#verify-your-projects-response-in-the-workspace) | Screened steady STL case and the structural extra for computation. The base workspace can reopen saved results. |
| Compare a surrogate against native CFD pressure | [Pressure benchmark](pressure-benchmark.md) | Python 3.11+ and the release wheel |
| Test how terrain roughness changes a wind profile | [Ground roughness walkthrough](ground-roughness.md) | A projected raster of roughness lengths and OpenFOAM v2512 |
| Compute a new flow field for your building | [Run a building](#run-a-building) | The workspace and OpenCFD OpenFOAM v2512, or the pinned Docker launcher |

## Your first result

Download `windforma-tower.html` and open the saved file in a browser. Both buildings, the pressure samples and their original CSVs are inside the file. The views and downloads work offline.

1. Set **Pressure surface** to **Target building** and select **Minimum Cp**. The ring marks the projected position of the face, including when geometry hides it. Choose **Plan** and follow the ring onto the roof.
2. Read the face centre, gauge pressure and data row. Choose **Source pressure CSV** and find the **102nd data row**, counting after the header. This is face index 101. Its centre is (3.818, 2.189, 39.999) m and its gauge pressure is −257.54 Pa.
3. Switch to **Surroundings**, keeping **Minimum Cp** selected. The new point is on the neighbouring building and the source link now downloads `context_pressure.csv`.

| Surface in the 45° case | Selected face | Cp | Gauge pressure | CSV data row |
| --- | --- | ---: | ---: | ---: |
| Target building | Minimum | −1.051 | −257.54 Pa | 102 |
| Target building | Maximum | +1.174 | +287.63 Pa | 27 |
| Surroundings | Minimum | −1.125 | −275.68 Pa | 117 |
| Surroundings | Maximum | +1.140 | +279.27 Pa | 189 |

Cp is gauge pressure divided by the reference dynamic pressure. Here, ½ × 1.225 kg/m³ × (20 m/s)² = 245 Pa. Dividing −257.54 Pa by 245 Pa gives −1.051. A negative value indicates suction relative to the outlet pressure. These extrema compare faces in one steady solution. Peak gust pressures require time-dependent or appropriate design-code evidence.

![The offline tower with the selected roof face and source CSV](images/workspace-pressure-face.jpg)

## Start the local workspace

From 0.13.0, `windforma app` opens the same workspace in a desktop window on Windows, macOS and Linux. [Install and run](install.md) · [Frame analysis](frame-analysis.md) · [Time history analysis](time-history.md)

Download the wheel from the release assets. In a Python 3.11+ virtual environment, open a terminal in the folder containing the wheel and run the two commands below. The server creates the `runs` directory in the current folder. Give `--root` an absolute path to store projects elsewhere. [Release files](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.13.0)

```sh
python -m pip install ./windforma-0.13.0-py3-none-any.whl
windforma workspace --root runs
```

Open the `http://127.0.0.1:…` address printed in the terminal. Keep the terminal running while you work. Choose **Open solved example**. **Diagnostics** shows the residual history, **Case files** provides the original outputs, and **OpenSees verification** opens the recorded structural check. The bundled example lives outside your project directory. Later, restart the workspace with the same root to reopen saved cases.

## Run a building

A new flow solution needs Python and either OpenCFD OpenFOAM v2512 or Docker. Start in a Python virtual environment and install the release wheel with the geometry extra. Windforma uses a native OpenFOAM v2512 when it finds one and otherwise starts the pinned OpenFOAM image through Docker. The image runs on Linux amd64 or with amd64 emulation and requires network access on its first pull. The release's separate Windforma CLI image contains the Python tools.

```sh
python -m pip install "windforma[geometry] @ https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-0.13.0-py3-none-any.whl"
windforma workspace --root runs
```

To choose how OpenFOAM starts, add `--foam-launcher native`, `--foam-launcher docker` or the path of your own launcher script. The repository's [`scripts/openfoam-docker`](https://github.com/concrete-sangminlee/windforma/blob/v0.13.0/scripts/openfoam-docker) is one such script.

Choose one starting point.

- **Reference tower.** Choose **Open solved example → Run this example** and enter a new case name. For a repeat of the reference case, keep the neighbour and the 45° wind at 20 m/s at 40 m.
- **Your building.** Choose **Create case → Import STL**. Upload the target STL and select its units. Optional surroundings must use the same units and coordinate frame. Check model dimensions, inlet speed, reference height and roughness. Wind bearings identify where wind comes from, clockwise from north. Global axes are east (X), north (Y) and up (Z).

| In the browser | What you do | What to inspect |
| --- | --- | --- |
| **Create case** | Save the inputs to a new case. | Open **Case inputs** and check the dimensions and wind bearing. |
| **Build OpenFOAM mesh → Review checked mesh** | Generate the mesh and open its checks. | Read the cell count and quality report. The reference tower has 53,349 cells. |
| **Run OpenFOAM → Open case results** | Let the solver finish, then turn on **Surface Cp samples**. | Read numerical screening, residuals and load stability. Check a face against its CSV. |

For a first comparison, hold the target and wind fixed, solve with and without the neighbour, then open **Compare STL cases → Effect of surroundings**. [Case setup and comparison](workspace.md#compare-the-effect-of-surroundings)

## What happens when you click Run

The workspace serves the browser from a Python process on your machine. Case creation writes your inputs and OpenFOAM dictionaries to a case folder under `--root`. For the steady STL workflow, OpenFOAM builds a background mesh with `blockMesh`, fits it to the surfaces with `snappyHexMesh` and checks it with `checkMesh`. The solve runs `simpleFoam`. Python reads the computed wall pressures, converts them to Pa, calculates Cp and integrates the pressure forces and moments. The browser reads these results as you change surfaces or views. Selecting another view leaves the saved solution available for further inspection.

| File in a solved STL case | What it answers |
| --- | --- |
| `inputs.json` | Which wind, reference height and solver settings did I use? |
| `log.checkMesh`, `log.simpleFoam`, `convergence.csv` | Did meshing finish, and how did the residuals evolve? |
| `building_pressure.csv`, `context_pressure.csv` | Which surface face produced this value, where is it, and what is its contribution? The context file applies when surroundings were solved. |
| `stl-summary.json` | What are the integrated loads and numerical checks for the case? |

## Share a pressure report

Open a solved steady STL case, or choose a solved direction inside a study. Under **Case files**, select **Download offline pressure report**. Send the saved HTML to a reviewer. The reviewer can open it in a browser with JavaScript enabled, select a surface and choose **Minimum Cp** or **Maximum Cp** to recover the face coordinates and the complete original CSV.

**Wind and terrain inputs** gives the prescribed roof-height inlet speed, reference pressure and roughness lengths. **Pressure forces and moments** gives separate XYZ vectors for each audited building surface, the closest point on its resultant axis to the case origin, and the signed torque along that axis. For a pressure force F, moment M about the origin and unit vector u along F, the closest point is (u × M)/|F| and the residual torque is M · u. The report omits the axis when the force magnitude is at or below 10⁻¹⁰ times the target building reference force (dynamic pressure × projected bounding box area).

Check the numerical screening label. Windforma compares each included input, geometry and CSV with the solve's SHA-256 digest when available. A changed file with a recorded digest blocks export. Older reports identify missing digest coverage. Each STL is limited to 32 MiB and each pressure CSV to 16 MiB. Surface previews sample the geometry and retain both pressure extremes. The embedded CSV keeps every original row.

To characterize a measured approach wind before setting the CFD inputs, choose **Wind record** in the sidebar. For two synchronized instruments choose **Compare paired probes** to inspect how their fluctuations relate at each frequency. [Single-record walkthrough](wind-record.md) · [Paired-probe guide](wind-coherence.md)

## Give loads to a structural engineer

1. In a solved STL case, open **Story loads**. Upload a CSV giving contiguous height intervals and the structural attachment node of each floor. Use metres and the case coordinate system. To learn the format on the reference tower, choose **Use four-story example schedule**. [Example schedule](../examples/geometry/trapezoid-stories.csv)
2. Choose **Calculate story loads** when using your own schedule. Check **Force and moment conservation verified**. Download **Structural loads CSV** and **Verification record JSON**. Keep the schedule with them.
3. For each floor, apply all three forces in N and three couples in N·m at the listed node. Keep floors from one wind direction together as one load case. For a directional study, **Governing winds by story** links each signed extremum to the simultaneous actions for every floor at that bearing.
4. For the bundled 45° case, the recorded OpenSees check recovers a horizontal base shear magnitude of **262.081 kN** and an overturning magnitude of **5.675409 MN·m** about the model origin. These values check load transfer. Designing members, checking drift and combining loads require the project's structural model. [Structural import and tolerances](structural-import.md)

![Structural import check showing story forces and moments](images/workspace-structural-import.jpg)

For a screened project, the story-loads page also accepts your beam stiffness, attachment masses and load timing. Calculate and save the response, compare it with OpenSees, then reopen it from the case page. [Project response walkthrough](building-response.md#verify-your-projects-response-in-the-workspace)

Open a saved response and choose **Edit a model copy** to change the stiffness, mass or damping while keeping the original case. **Calculate and compare** overlays both time histories and shows the signed peak at each node. [Compare two structural models](building-response.md#compare-two-structural-models)

## Use a design standard or compare with measurements

**Code-based design.** Open **Wind design**, select KDS 41 12 00:2022 or ASCE/SEI 7-22, and choose **Wall strips** or **Wall cladding**. The flat-roof uplift worksheet covers the documented KDS case. Enter the site wind speed, its source, applicable terrain or exposure, dimensions and the required coefficients. KDS uses a 10-minute mean basic speed and ASCE uses a 3-second gust. For cladding, start with **Create wall cladding worksheet**. Review the governing internal-pressure sign before exporting the calculation record and CSV. Project-specific coefficients, applicability and load combinations remain engineering decisions. [Procedures and scope](wind-design.md)

**Validation.** Open **Pressure validation** for modeled and measured facade pressures. The bundled TPU comparison documents the origin of its reference values, the discrepancies and mesh sensitivity. Converged residuals support a numerical check. Comparing the computed pressures with measurements at matched locations and conditions addresses aerodynamic accuracy. [TPU data and limitations](tpu-validation.md)

## If your result looks wrong

| Symptom | What to check |
| --- | --- |
| You can view the tower but cannot create your own case | Open the Python workspace for case creation. The offline HTML contains a fixed solved scene. |
| Yesterday's case list is empty | Check the absolute path of `--root`. A relative `runs` path changes with the terminal's current directory. |
| The mesh stops or the building appears at an unexpected size | Check source units, shared axes, the OpenFOAM launcher and the failing stage log. For an interrupted STL attempt, **Duplicate to retry** prepares a new case and preserves the first attempt. |
| A structural resultant disagrees | Compare wind bearing, units, load-case ID and attachment coordinates. For a common origin, include each node's moment arm crossed with its force as well as its local couple. |
