# Windforma facade pressure benchmark v1

Windforma contributors generated these numerical results using OpenCFD OpenFOAM v2512. The dataset is distributed under Apache License 2.0. Keep the enclosed LICENSE with redistributed copies.

- `split.json` records the 13 case IDs, 40 m building height, plan dimensions, meteorological wind directions and fixed training/test assignment.
- `faces/<case_id>.csv` holds the final native face coordinates (m), area (m²), gauge pressure (Pa) and nondimensional Cp. `face_index` is local to the named facade. The five surfaces include the roof.
- `native.json` records the reference build, file hashes, mesh counts and numerical screening for each case.
- `cost.json` records measured Linux wall time and peak RSS for native solvers and the reference prediction processes on the same logical CPU.

Use only the training case labels when fitting a predictor. Evaluate on the four joint holdouts. Submitted extrema represent the spatial minimum and maximum over faces on each final steady surface. [Scoring and reproduction guide](https://github.com/concrete-sangminlee/windforma/blob/v0.7.0/docs/pressure-benchmark.md)
