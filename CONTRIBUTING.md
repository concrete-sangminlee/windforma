# Contributing

Set up Python 3.11 or newer and install the project from its checkout.

```bash
python -m pip install -e '.[geometry]'
python -m unittest discover -s tests -v
```

For changes to OpenFOAM dictionaries, boundary conditions, meshing, or results, run the example using either a native OpenCFD OpenFOAM v2512 environment or the pinned Docker launcher.

```bash
windforma run examples/box.toml --case runs/box-check \
  --foam-launcher ./scripts/openfoam-docker --require-converged
```

Use a new case directory on each run. Attach the input TOML, `summary.json`, and relevant `log.*` files to the pull request when they help reproduce a result. Generated cases and build files belong in the ignored output directories. Describe changes to coefficient definitions, units, wind direction, or output fields in the pull request and update the corresponding documentation and tests.

For numerical changes, include a comparison against the previous implementation or a published reference and report both convergence and changes in the quantities of interest. See the [validation procedure](docs/validation.md).

Write code without explanatory comments. Document numerical assumptions, conventions and workflow details in the relevant guide. Use descriptive names, error messages and public API docstrings.

## Browser changes

The browser acceptance script starts the installed application, imports a target and surroundings, executes OpenFOAM, and checks structural exports. It captures the mobile and desktop result screens in a new output directory.

```bash
python -m pip install '.[structural]' 'playwright==1.62.0'
python -m playwright install chromium
python scripts/check-workspace-browser.py runs/browser-acceptance
```

Include a screenshot when a pull request changes navigation or presentation. Check the affected flow by keyboard and at narrow viewport widths. For solver or diagnostic changes, retain the numerical output and the inputs needed to reproduce it.

## Share a benchmark

Record the reference source, geometry, units, inflow conditions, mesh and solver versions. Mark synthetic data and short numerical exercises explicitly. Cite the original authors and follow the dataset license. For a published study, cite the [software](CITATION.cff) and include the exact Windforma commit you ran.

Unless explicitly stated otherwise, contributions intentionally submitted for inclusion in Windforma are covered by section 5 of the Apache License, Version 2.0. [Project license](LICENSE)

Read the [code of conduct](CODE_OF_CONDUCT.md) before participating in project discussions.
