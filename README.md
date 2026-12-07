# Windforma

[![Windforma, open-source building wind engineering. An illustration of wind flowing past a tower and surrounding buildings.](docs/images/windforma-cover.png)](docs/workspace.md#open-a-solved-example)

[![Continuous integration](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml)
[![Apache License 2.0](https://img.shields.io/badge/License-Apache%202.0-0f6f62)](LICENSE)

Windforma is an open-source OpenFOAM workbench for wind and structural engineers. Import building geometry, run a wind case, inspect facade pressures, and transfer forces and moments to structural nodes. Use the local browser workspace for interactive review and the Python CLI for repeatable studies.

[Releases](https://github.com/concrete-sangminlee/windforma/releases) · [User guide](docs/user-guide.md) · [Documentation](docs/index.md) · [Quick start](#quick-start) · [Screenshots](#screenshots) · [Engineering validation](#validation) · [KDS and ASCE worksheets](docs/wind-design.md) · [Contribute](CONTRIBUTING.md)

## Quick start

**Open the tower in your browser.** Download `windforma-tower.html` and open the saved file. Select **Minimum Cp** or **Maximum Cp**, switch between the target and surroundings, and download the original pressure CSV. The example runs offline without software installation. [Download the interactive tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.8.0/windforma-tower.html)

For the full workspace, install the release wheel in a Python 3.11 or later virtual environment. Run `windforma workspace --root runs` and open **Open solved example**. The release includes the wheel, source archive and SHA-256 checksums. [Engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.8.0)

Share your own solved steady STL case from **Case files → Download offline pressure report**. Inspect wind and terrain inputs, locate the extreme pressure face and recover the force axis and residual torque. From the workspace home page, **Wind record** analyzes measured velocities, integral length and a selectable averaging window. [Pressure report guide](docs/user-guide.md#share-a-pressure-report) · [Wind record example](docs/wind-record.md)

Inspect how the tower moves under its simultaneous pressure loads. Choose **Open solved example → Building response** for signed displacement, node-to-node drift and a time-step comparison against an analytical cantilever. [Response plots and verification](docs/building-response.md)

Benchmark a pressure predictor on buildings and winds held out together. Compare native and predicted mean, minimum and maximum surface Cp from the workspace, or score your own CSV offline. [Pressure benchmark](docs/pressure-benchmark.md)

Study how wind adjusts to a change in terrain. Apply a projected roughness map, inspect the ground face assignments and compare sampled velocity and turbulence profiles with a uniform control. [Ground roughness experiment](docs/ground-roughness.md)

To work from a checkout, use the commands below.

```bash
git clone https://github.com/concrete-sangminlee/windforma.git
cd windforma
python -m venv .venv
source .venv/bin/activate
python -m pip install .
windforma workspace --root runs
```

Use Python 3.11 or later. Open the URL printed in the terminal and choose **Open solved example**. The bundled OpenFOAM case includes interactive target and surroundings pressures, residuals, the run summary, a four-story structural loads CSV, and a verified OpenSees import. You can explore it without installing OpenFOAM or Docker. [Workspace walkthrough](docs/workspace.md#open-a-solved-example)

### Run a case with OpenFOAM

Use native OpenCFD OpenFOAM v2512 or the pinned Linux amd64 Docker launcher. Install the geometry extra for workflows that need projected geometry. From **Open solved example**, choose **Run this example** to start with the 40 m tower, its neighbor and the reference wind. You can change the inputs or use **Import STL** for your own geometry. [Run the tower example](docs/workspace.md#run-the-tower-example)

```bash
python -m pip install '.[geometry]'
windforma workspace --root runs --foam-launcher ./scripts/openfoam-docker
```

The command line also runs a rectangular reference case.

```bash
windforma run examples/box.toml --case runs/box-reference \
  --foam-launcher ./scripts/openfoam-docker --require-converged
```

`--require-converged` preserves the reports and returns status 2 when the numerical screening criteria require review. Generate inputs with `windforma prepare`, solve prepared rectangular cases with `windforma run-prepared`, and regenerate saved reports with `windforma report`. See the [validation guide](docs/validation.md) for executable examples and launcher settings.

## Screenshots

[![Windforma workbench with a solved example, rectangular case creation and STL import](docs/images/workspace-workbench.jpg)](docs/workspace.md#open-a-solved-example)

| Locate minimum and maximum surface Cp | Compare the effect of surroundings |
| --- | --- |
| [![Minimum Cp located on the tower roof with coordinates, gauge pressure and the source CSV row](docs/images/workspace-pressure-face.jpg)](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp) | [![Comparison of isolated and surrounded building cases](docs/images/workspace-context-comparison.jpg)](docs/workspace.md#compare-the-effect-of-surroundings) |
| **Design wall cladding** | **Export structural loads** |
| [![KDS wall cladding report showing inward and outward pressure envelopes](docs/images/workspace-wall-cladding.jpg)](docs/wind-design.md#exterior-wall-cladding) | [![Four story loads with force and moment conservation](docs/images/workspace-story-loads.jpg)](docs/workspace.md#export-structural-loads) |
| **Run the reference tower** | **Check KDS flat-roof uplift** |
| [![Editable tower example with project wind conditions and optional surroundings](docs/images/workspace-tower-setup.jpg)](docs/workspace.md#run-the-tower-example) | [![KDS roof panel footprints, zones and signed uplift pressures](docs/images/workspace-roof-uplift.jpg)](docs/wind-design.md#kds-flat-roof-uplift) |
| **Review pressure force spectra** | **Compare pressure tap bands** |
| [![Frequency band comparison and force diagnostic controls](docs/images/workspace-force-diagnostics.jpg)](docs/workspace.md#review-pressure-force-diagnostics) | [![CFD and TPU pressure taps by height and facade position](docs/images/workspace-tpu-tap-bands.jpg)](docs/tpu-validation.md) |

| **Find governing winds by story** | **Verify load transfer in OpenSees** |
| --- | --- |
| [![Governing wind bearings for signed forces and moments at the tower nodes](docs/images/workspace-story-directions.jpg)](docs/workspace.md#find-governing-winds-by-story) | [![OpenSees verification with story forces, base shear and overturning for the reference tower](docs/images/workspace-structural-import.jpg)](docs/structural-import.md) |

[OpenFOAM case preview](docs/images/social-preview.jpg) · [Mobile workbench](docs/images/workspace-workbench-mobile.jpg) · [Mobile STL import](docs/images/workspace-setup-mobile.jpg) · [TPU benchmark gallery](docs/tpu-validation.md)

## Workflow

| Stage | What Windforma supports |
| --- | --- |
| Geometry and site | Rectangular buildings, STL with explicit units, a common coordinate frame for surrounding structures, and import topology checks |
| Wind and mesh | Meteorological wind bearings, neutral or tabulated inlet profiles, independent wall roughness, domain margins, targeted wake refinement, and prism layers |
| Measured wind | [Single-record turbulence and moving averages](docs/wind-record.md) and [paired-probe coherence and phase](docs/wind-coherence.md) |
| Calculate | Steady incompressible k–ε RANS, k–ω SST for imported STL cases, serial and MPI execution, directional studies, and fixed-step URANS experiments |
| Design worksheets | KDS 41 12 00:2022 and ASCE/SEI 7-22 velocity pressures, enclosed-wall strips and [exterior wall cladding envelopes](docs/wind-design.md#exterior-wall-cladding) |
| Diagnose | Solver histories, mesh diagnostics, wall y+ and area coverage, pressure taps, observed Cp comparisons, and side-by-side scene results |
| Export | Pressure, force and moment histories, directional envelopes, and story loads in SI units with equilibrium checks and source fingerprints |

The global frame is east (+X), north (+Y), and up (+Z). Wind direction is the bearing the wind comes from, clockwise from north. A 270° wind travels east. Gauge pressure uses the outlet as its reference. Cp divides gauge pressure by the input reference dynamic pressure. Overall pressure moments are reported about the model origin. Each exported story couple is about its attachment node.

### Outputs

| File | Contents |
| --- | --- |
| `summary.json` or `stl-summary.json` | Saved numerical results, forces and moments, and relevant input fingerprints |
| `facade_pressure.csv` or `building_pressure.csv` | Surface pressure samples and coefficients |
| `convergence.csv` | Steady iteration residuals, continuity errors, and loads |
| `transient-summary.json` | Physical time plan, checked execution inputs, wall y+ and native load fingerprints |
| `postProcessing/`, `VTK/`, `log.*` | Raw OpenFOAM monitors, surface exports, and solver logs |

## Validation

| Benchmark | Verified scope |
| --- | --- |
| AIJ Case A wind tunnel | 186 velocity and turbulence comparisons on a 57,917-cell model with measured inlet profiles. Streamwise RMSE was 1.016 m/s. Wall y+ and three-grid sensitivity are documented. |
| TPU T114_4 pressure pilot | Four published secondary-source facade means. Cp RMSE was 0.473 on 92,910 cells and 0.469 on 748,732 cells. A large north-face pressure discrepancy persisted. |
| [OpenSees structural import](docs/structural-import.md) | Four stories and 24 signed load components checked against OpenFOAM pressures. The support recovers 262.081 kN of base shear and 5.675409 MN·m of overturning at the origin. |
| Fixed-step OpenFOAM runs | Native URANS start-up execution, Courant checks, matched time-step sensitivity, and synchronized force and moment histories. |
| UF wind-tunnel unsteady force pilot | Equal-duration pressure-force comparisons. The peak deficit was 34–37% for smooth-inlet URANS and approximately 22% for LES with assumed synthetic inflow. |

Numerical screening checks solver residuals and load stability. Engineering use requires applicable wind-tunnel or field evidence, grid and time resolution checks, and review against the relevant loading standard. The transient examples exercise resolved model-time loads. Design pressures and peaks require separate evidence.

[Validation procedures and data sources](docs/validation.md) · [Performance checks](docs/performance.md) · [Development roadmap](docs/roadmap.md)

## Develop

```bash
python -m unittest discover -s tests -v
```

See [Contributing](CONTRIBUTING.md) for the native OpenFOAM and browser checks used in CI. Report a problem, suggest a workflow improvement, or propose a benchmark in [GitHub Issues](https://github.com/concrete-sangminlee/windforma/issues/new/choose). If Windforma helps your work, star the repository to follow its development. Use [CITATION.cff](CITATION.cff) to cite Windforma in research.

## License

Windforma is licensed under the Apache License, Version 2.0. Previously distributed MIT copies retain their original terms. Third-party solvers and external benchmark data are subject to their respective licenses. [Apache License 2.0](LICENSE) · [Notices](NOTICE) · [Original MIT notice](LICENSES/MIT-legacy.txt)
