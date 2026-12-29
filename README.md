# Windforma

[![Windforma. Open-source building wind engineering. An illustration of wind passing a tower.](docs/images/windforma-cover.png)](docs/gallery.md)

**Trace wind on a building from facade pressure to structural drift.** Windforma is a Python workbench for wind and structural engineers. OpenFOAM solves the flow and OpenSees solves the frame, including earthquake and gust time histories. Work in one application on Windows, macOS and Linux, or run repeatable studies from the command line.

**[Download the interactive tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html)** · **[Take the visual tour](docs/gallery.md)** · **[Read the user guide](docs/user-guide.md)**

[![CI on main](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml) · [v0.13.0 engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.13.0) · [Apache 2.0](LICENSE) · [Cite Windforma](CITATION.cff)

## Quick start

**Open the application.** In a Python 3.11+ virtual environment, install the release wheel and start the app. It opens in its own window, or in your browser when no window toolkit is installed. The solved tower, the frame analysis and both time-history examples come with the package and need no solver. [Install and run on each platform](docs/install.md)

```sh
python -m pip install "windforma[structural,geometry,desktop] @ https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-0.13.0-py3-none-any.whl"
windforma app
```

**Run your first earthquake.** Choose **Time history** in the sidebar, keep the defaults and choose **Run analysis**. Five guided steps describe the building, the frame, the weight of the floors, the ground motion and the damping; the result explains itself in plain language and is checked against two independent solutions. The weight of the building acts on the swaying columns (P-Δ), and every story reports its stability coefficient. Enter a design spectrum and the record is scaled to it, with the factor confirmed by a separate check. Run seven records in one go and read the mean response that design codes ask for, with the two directions of each record exchanged as well if your code asks for it. No record at hand? A response spectrum analysis needs only the design spectrum: it combines the peak responses of all vibration modes and checks each mode against OpenSees. For a building in Korea, the seismic zone and the site class are enough: Windforma works the design spectrum out and shows every step with its clause. Name the structural system and the seismic class, and a suite or a response spectrum analysis also states the design story shears and drifts of KDS 41 17 00:2022, step by step with the clause behind each, and the design force of every column and beam, combined with gravity loads when you enter a live load. For a concrete frame it can then size the reinforcement of every beam. **Print report** turns a result into a calculation report for paper or PDF that names the software versions and the SHA-256 of the analysis record. [Time history guide](docs/time-history.md) · [Scaling to a design spectrum](docs/time-history.md#scale-a-record-to-a-design-spectrum) · [Suites of records](docs/time-history.md#run-a-suite-of-records) · [Response spectrum analysis](docs/time-history.md#response-spectrum-analysis) · [KDS design values](docs/time-history.md#design-values-to-kds-41-17-002022)

**Explore without installing anything.** Open the downloaded `windforma-tower.html` in a browser, choose **Target building → Minimum Cp**, then **Source pressure CSV**. On the 45° example, the selected roof face has Cp = −1.051 and gauge pressure −257.54 Pa. The viewer and both source tables work offline. [Download the viewer](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower.html) · [Follow the example](docs/user-guide.md#your-first-result)

**Review a structural design change.** Open the offline comparison to see how a 25% increase in Iₓ changes the 45° tower’s signed Y displacement at 38 m. Choose **Project drift check** to see which interval governs. At an illustrative 0.04% limit, the baseline reaches 112.16% utilization and the candidate reaches 83.97%. [Download the worked report](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-response-comparison.html) · [Check your project limit](docs/building-response.md#check-a-project-drift-limit)

**Serve the workspace to a browser.** The base wheel opens the solved tower, its pressure data and the saved structural results without any extra. Download the wheel and open a terminal in its folder. In a Python 3.11+ virtual environment, run the commands below. Open the local address printed in the terminal and choose **Open solved example**. [Download the Python wheel](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-0.13.0-py3-none-any.whl)

```sh
python -m pip install \
  ./windforma-0.13.0-py3-none-any.whl
windforma workspace --root runs
```

### Run a case with OpenFOAM

A fresh solve needs OpenFOAM v2512. Windforma uses a native install when it finds one and otherwise starts the pinned OpenFOAM image through Docker, so have one of the two ready before you start the application. Choose **Run this example** for the reference tower or **Import STL** for your own building, and follow the mesh and the solve on the page while they run. [Setup and prerequisites](docs/user-guide.md#run-a-building) · [OpenFOAM on each platform](docs/install.md#openfoam) · [CLI example](docs/validation.md)

```sh
windforma app --foam-launcher docker
```

`--foam-launcher` is optional. Give it `native`, `docker` or the path of your own launcher script to choose how OpenFOAM starts.

## Screenshots

**Shake a frame and watch every floor.** The ten-story example shows peak drift by story, the roof history and the response spectrum of the record. Press play, or click a history to move the building to that instant. [Earthquake and gust time histories](docs/time-history.md)

[![A ten-story frame in a synthetic earthquake with its drift profile, roof displacement history and verification status](docs/images/workspace-time-history.jpg)](docs/time-history.md)

**Watch the solver work.** While a three-direction study runs, the page lists each OpenFOAM step and plots the residuals and the along-wind force from the solver logs. A pill in the top bar follows the run from every other page. During a single solve the 3D view also colours the building with the pressure at a recent iteration, labelled as unconverged. [What each reading means](docs/workspace.md#watch-a-run-while-it-works) · [Watch the pressure settle](docs/workspace.md#watch-the-pressure-settle)

[![A direction study in progress with its progress ring, wind direction chips, OpenFOAM steps and live residual and force charts](docs/images/workspace-run-monitor.jpg)](docs/workspace.md#watch-a-run-while-it-works)

**Carry CFD story loads into an OpenSees frame.** Ninety columns and 120 beams respond to the 45° wind on the reference tower. Switch between the load history, the static deflection and each vibration mode, combine the wind forces of every member with gravity loads by KDS 41 12 00, size the reinforcement of the concrete beams and columns by KDS 14 20, check the joints between them, place real bars, and download the reinforcement drawings for a CAD program. [Frame analysis](docs/frame-analysis.md)

[![The tower moment frame deflects under orange story-load arrows beside its drift profile and roof displacement history](docs/images/workspace-frame-analysis.jpg)](docs/frame-analysis.md)

**Find the face behind a pressure extreme.** The marker, face coordinates and CSV row identify the same sample in the solved tower. Switch to the neighbouring building to inspect the other surface. [Pressure inspection walkthrough](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

[![A marker on the tower identifies the minimum-Cp face and its row in the source pressure CSV](docs/images/workspace-pressure-face.jpg)](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

**Follow that wind direction into a structural model.** Across four attachment nodes, the same 45° pressure field drives two independent bending calculations. The first plot shows their Y displacement at 38 m. The second shows where the largest signed drift occurs for each axis. [Model, assumptions and results](docs/building-response.md) · [Download the inputs and time histories](https://github.com/concrete-sangminlee/windforma/releases/download/v0.13.0/windforma-tower-response-v1.zip)

[![Analytical and OpenSees displacement histories overlap at the highest attachment. Peak drift grows in magnitude with height in both bending planes.](docs/images/tower-response-verification.png)](docs/building-response.md)

[Browse the full gallery of wind, pressure, design and structural results](docs/gallery.md)

## Workflow

| What do you need? | Start here |
| --- | --- |
| Install the application on Windows, macOS or Linux | [Install and run](docs/install.md) |
| Import a building and surroundings, solve the flow and compare directions | [Workspace walkthrough](docs/workspace.md) |
| Apply CFD story loads to a 3D OpenSees moment frame | [Frame analysis](docs/frame-analysis.md) |
| Run an earthquake or gust time history, step by step | [Time history analysis](docs/time-history.md) |
| Recover simultaneous story loads and check base shear and overturning | [Directional story loads](docs/workspace.md#find-governing-winds-by-story) · [OpenSees import](docs/structural-import.md) |
| Calculate displacement and drift for a solved project using your masses, stiffness and timing | [Project response](docs/building-response.md#verify-your-projects-response-in-the-workspace) · [Compare two structural models](docs/building-response.md#compare-two-structural-models) |
| Calculate supported KDS 41 12 00:2022 and ASCE/SEI 7-22 wind loads | [Design worksheets, inputs and scope](docs/wind-design.md) |
| Inspect a measured wind record or compare synchronized probes | [Turbulence and gust windows](docs/wind-record.md) · [Coherence and phase](docs/wind-coherence.md) |
| Test a terrain roughness map or a facade pressure surrogate | [Mapped ground experiment](docs/ground-roughness.md) · [Held-out pressure benchmark](docs/pressure-benchmark.md) |

### Outputs

Each solved case retains its inputs, solver summary, pressure tables and OpenFOAM logs. Structural exports preserve SI units, wind direction, each node's reference point and source fingerprints. Share a self-contained pressure report with a colleague, or use the signed CSVs in a structural workflow. [Share a report](docs/user-guide.md#share-a-pressure-report) · [Handoff to a structural engineer](docs/user-guide.md#give-loads-to-a-structural-engineer)

## Validation

| Question | Reproducible result |
| --- | --- |
| How closely does CFD reproduce measured flow? | AIJ Case A includes 186 velocity and turbulence comparisons. Streamwise velocity RMSE was 1.016 m/s on 57,917 cells. [Setup and results](docs/validation.md) |
| How well are facade means and unsteady peaks captured? | The TPU T114_4 pilot retained a large north-face discrepancy after mesh refinement. The UF force pilot recorded a 34–37% peak deficit with smooth-inlet URANS. [TPU comparison](docs/tpu-validation.md) · [UF pilot](docs/validation.md) |
| Does the pressure load arrive at the structural nodes? | All 24 signed components passed. The base recovered 262.081 kN horizontal shear and 5.675409 MN·m overturning about the origin. [Load transfer](docs/structural-import.md) |
| Do two solvers agree on the illustrative tower response? | A 0.010 s step exceeded the Y displacement and drift limits. At 0.005 s both directions passed. The input is one steady CFD field scaled by a prescribed 0.5 s ramp. [Response verification](docs/building-response.md) |
| Do the time histories match independent solutions? | For the ten-story earthquake example with the weight of the building on its columns (P-Δ), OpenSees and an independent Newmark solution differ by 3.1 × 10⁻¹¹ of the peak, and peak values lie within 0.77% of the exact solution for the record. The largest force of every column and beam, rebuilt from the floor motion, matches the envelope OpenSees records in each member within 6 × 10⁻¹². The gust example reaches 0.42%. Across the seven-record suite example the largest peak difference is 1.07%, and independent oscillators put the scaled suite at 0.9998 of the design spectrum. In the response spectrum example, OpenSees under the inertia forces of each mode matches the modal solution within 7.2 × 10⁻¹². [Verification in every run](docs/time-history.md#how-each-run-is-verified) |

Windforma does not replace general-purpose structural or CFD suites. [Where it stands and what comes next](docs/roadmap.md#position-against-commercial-software)

[Engineering validation](docs/validation.md) · [Performance measurements](docs/performance.md) · [Development roadmap](docs/roadmap.md)

## Develop

Install from a checkout and run `python -m unittest discover -s tests -v`. The contribution guide covers the native OpenFOAM and browser checks. Use the issue forms to report a reproducible defect, propose a workflow or submit an engineering benchmark. [Contributing](CONTRIBUTING.md) · [Get help](SUPPORT.md) · [Open an issue](https://github.com/concrete-sangminlee/windforma/issues/new/choose)

## License

Windforma is distributed under Apache License 2.0. Previously distributed MIT copies retain their terms. Third-party solvers and external benchmark data carry their respective licenses. [License](LICENSE) · [Notices](NOTICE) · [Historical MIT notice](LICENSES/MIT-legacy.txt)
