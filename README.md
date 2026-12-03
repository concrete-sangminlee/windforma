# Windforma

**OpenFOAM workflows for building wind engineering**

Windforma is an open-source Python application with a local browser workspace and a command-line interface. Set up building geometry and atmospheric inflow, run OpenFOAM, inspect the pressure and load results, and transfer loads to structural models.

[![Continuous integration](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/concrete-sangminlee/windforma/actions/workflows/ci.yml)

[Quick start](#quick-start) · [Workflow](#workflow) · [Validation](#validation) · [TPU benchmark](docs/tpu-validation.md) · [Wind design worksheets](docs/wind-design.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)

[![Windforma workspace showing a 45° OpenFOAM case and signed pressure samples](docs/images/workspace-results.jpg)](docs/workspace.md)

## Quick start

Use Python 3.11 or later and OpenCFD OpenFOAM v2512. The Docker launcher below uses a pinned Linux amd64 image. A native v2512 installation on your shell path can run the same cases by omitting the launcher option.

```bash
git clone https://github.com/concrete-sangminlee/windforma.git
cd windforma
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[geometry]'
windforma workspace --root runs --foam-launcher ./scripts/openfoam-docker
```

Open the loopback URL printed in the terminal. Create a rectangular case or import `examples/geometry/trapezoid.stl` using metres. Select a wind direction, build and check the mesh, then run OpenFOAM. The case page displays loads, pressure, convergence, mesh quality and wall y+. Saved results remain in the case directory.

[Workspace walkthrough](docs/workspace.md) · [Compare surroundings](docs/workspace.md#compare-the-effect-of-surroundings) · [Structural exports](docs/workspace.md#export-structural-loads)

For a first run from the command line:

```bash
windforma run examples/box.toml --case runs/box-reference \
  --foam-launcher ./scripts/openfoam-docker --require-converged
```

`--require-converged` preserves the reports and returns status 2 when the numerical screening criteria require review. Generate inputs with `windforma prepare`, solve prepared rectangular cases with `windforma run-prepared`, and regenerate saved reports with `windforma report`. See the [validation guide](docs/validation.md) for executable examples and launcher settings.

## Workflow

| Stage | What Windforma supports |
| --- | --- |
| Geometry and site | Rectangular buildings, STL with explicit units, a common coordinate frame for surrounding structures, and import topology checks |
| Wind and mesh | Meteorological wind bearings, neutral or tabulated inlet profiles, independent wall roughness, domain margins, targeted wake refinement, and prism layers |
| Calculate | Steady incompressible k–ε RANS, k–ω SST for imported STL cases, serial and MPI execution, directional studies, and fixed-step URANS experiments |
| Design worksheets | KDS 41 12 00:2022 and ASCE/SEI 7-22 velocity pressures, enclosed-wall strips and [exterior wall cladding envelopes](docs/wind-design.md#exterior-wall-cladding) |
| Diagnose | Solver histories, mesh diagnostics, wall y+ and area coverage, pressure taps, observed Cp comparisons, and side-by-side scene results |
| Export | Pressure, force and moment histories, directional envelopes, and story loads in SI units with equilibrium checks and source fingerprints |

The global frame is east (+X), north (+Y), and up (+Z). Wind direction is the bearing the wind comes from, clockwise from north. A 270° wind travels east. Gauge pressure uses the outlet as its reference. Cp divides gauge pressure by the input reference dynamic pressure. Structural moments are about the centre of the building base.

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
| Fixed-step OpenFOAM runs | Native URANS start-up execution, Courant checks, matched time-step sensitivity, and synchronized force and moment histories. |
| UF wind-tunnel unsteady force pilot | Equal-duration pressure-force comparisons. The peak deficit was 34–37% for smooth-inlet URANS and approximately 22% for LES with assumed synthetic inflow. |

Numerical screening checks solver residuals and load stability. Engineering use requires applicable wind-tunnel or field evidence, grid and time resolution checks, and review against the relevant loading standard. The transient examples exercise resolved model-time loads. Design pressures and peaks require separate evidence.

[Validation procedures and data sources](docs/validation.md) · [Performance checks](docs/performance.md) · [Development roadmap](docs/roadmap.md)

## Develop

```bash
python -m unittest discover -s tests -v
```

See [Contributing](CONTRIBUTING.md) for the native OpenFOAM and browser checks used in CI. Use [CITATION.cff](CITATION.cff) to cite Windforma in research. Windforma is distributed under the [MIT license](LICENSE).
