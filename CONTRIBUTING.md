# Contributing

Set up Python 3.11 or newer, then run the package tests from the checkout.

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

For changes to OpenFOAM dictionaries, boundary conditions, meshing, or results, run the example using either a native OpenCFD OpenFOAM v2512 environment or the pinned Docker launcher.

```bash
windforma run examples/box.toml --case runs/box-check \
  --foam-launcher ./scripts/openfoam-docker --require-converged
```

Use a new case directory on each run. Attach the input TOML, `summary.json`, and relevant `log.*` files to the pull request when they help reproduce a result. Generated cases and build files belong in the ignored output directories. Describe changes to coefficient definitions, units, wind direction, or output fields in the pull request and update the corresponding documentation and tests.

For numerical changes, include a comparison against the previous implementation or a published reference and report both convergence and changes in the quantities of interest. See the [validation procedure](docs/validation.md).
