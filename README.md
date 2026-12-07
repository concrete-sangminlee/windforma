# Windforma

[![Windforma. Open-source building wind engineering. An illustration of wind passing a tower.](docs/images/windforma-cover.png)](docs/gallery.md)

**Trace wind on a building from facade pressure to structural drift.** Windforma is a Python and OpenFOAM workbench for wind and structural engineers. Use the local browser workspace to inspect a solved case, or run repeatable studies from the command line.

**[Download the interactive tower](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-tower.html)** · **[Take the visual tour](docs/gallery.md)** · **[Read the user guide](docs/user-guide.md)**

[![CI on main](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml) · [v0.12.0 engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.12.0) · [Apache 2.0](LICENSE) · [Cite Windforma](CITATION.cff)

## Quick start

**Explore without installing anything.** Open the downloaded `windforma-tower.html` in a browser, choose **Target building → Minimum Cp**, then **Source pressure CSV**. On the 45° example, the selected roof face has Cp = −1.051 and gauge pressure −257.54 Pa. The viewer and both source tables work offline. [Download the viewer](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-tower.html) · [Follow the example](docs/user-guide.md#your-first-result)

**Review a structural design change.** Open the offline comparison to see how a 25% increase in Iₓ changes the 45° tower’s signed Y displacement at 38 m. Choose **Project drift check** to see which interval governs. At an illustrative 0.04% limit, the baseline reaches 112.16% utilization and the candidate reaches 83.97%. [Download the worked report](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-response-comparison.html) · [Check your project limit](docs/building-response.md#check-a-project-drift-limit)

**Start the full workspace.** Download the wheel and open a terminal in its folder. In a Python 3.11+ virtual environment, run the commands below. Open the local address printed in the terminal and choose **Open solved example**. The solved tower, pressure data and structural results come with the wheel. [Download the Python wheel](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-0.12.0-py3-none-any.whl)

```sh
python -m pip install \
  ./windforma-0.12.0-py3-none-any.whl
windforma workspace --root runs
```

### Run a case with OpenFOAM

For a fresh solve, open a terminal at the root of a v0.12.0 checkout. Install the geometry extra and start the pinned OpenFOAM v2512 Docker launcher. Choose **Run this example** for the reference tower or **Import STL** for your own building. [Get the tagged source](https://github.com/concrete-sangminlee/windforma/tree/v0.12.0) · [Setup and prerequisites](docs/user-guide.md#run-a-building) · [CLI example](docs/validation.md)

```sh
python -m pip install '.[geometry]'
windforma workspace --root runs \
  --foam-launcher ./scripts/openfoam-docker
```

## Screenshots

**Find the face behind a pressure extreme.** The marker, face coordinates and CSV row identify the same sample in the solved tower. Switch to the neighbouring building to inspect the other surface. [Pressure inspection walkthrough](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

[![A marker on the tower identifies the minimum-Cp face and its row in the source pressure CSV](docs/images/workspace-pressure-face.jpg)](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

**Follow that wind direction into a structural model.** Across four attachment nodes, the same 45° pressure field drives two independent bending calculations. The first plot shows their Y displacement at 38 m. The second shows where the largest signed drift occurs for each axis. [Model, assumptions and results](docs/building-response.md) · [Download the inputs and time histories](https://github.com/concrete-sangminlee/windforma/releases/download/v0.12.0/windforma-tower-response-v1.zip)

[![Analytical and OpenSees displacement histories overlap at the highest attachment. Peak drift grows in magnitude with height in both bending planes.](docs/images/tower-response-verification.png)](docs/building-response.md)

[Browse the full gallery of wind, pressure, design and structural results](docs/gallery.md)

## Workflow

| What do you need? | Start here |
| --- | --- |
| Import a building and surroundings, solve the flow and compare directions | [Workspace walkthrough](docs/workspace.md) |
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

[Engineering validation](docs/validation.md) · [Performance measurements](docs/performance.md) · [Development roadmap](docs/roadmap.md)

## Develop

Install from a checkout and run `python -m unittest discover -s tests -v`. The contribution guide covers the native OpenFOAM and browser checks. Use the issue forms to report a reproducible defect, propose a workflow or submit an engineering benchmark. [Contributing](CONTRIBUTING.md) · [Get help](SUPPORT.md) · [Open an issue](https://github.com/concrete-sangminlee/windforma/issues/new/choose)

## License

Windforma is distributed under Apache License 2.0. Previously distributed MIT copies retain their terms. Third-party solvers and external benchmark data carry their respective licenses. [License](LICENSE) · [Notices](NOTICE) · [Historical MIT notice](LICENSES/MIT-legacy.txt)
