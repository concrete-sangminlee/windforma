# Facade pressure surrogate benchmark

Can a model recover the pressure on a building shape and wind direction that were both absent from its training set? Windforma v1 supplies native OpenFOAM surface pressures for that comparison. The inputs are five isolated, flat-roof rectangular prisms, all 40 m tall, on level ground with the same atmospheric inlet. Windforma generated the inputs and results for redistribution under Apache-2.0.

[Download the standalone dataset ZIP](https://github.com/concrete-sangminlee/windforma/releases/download/v0.7.0/windforma-pressure-benchmark-v1.zip)

## Try the benchmark

Install Windforma and run `windforma workspace --root runs`. Open **Pressure benchmark**, choose a held-out case and pressure metric, then select **Compare**. Each line joins the native and predicted value for one surface. The table gives the signed difference. Download the native face table for the selected building and wind, the reference prediction CSV, or the scores with all native targets. The packaged dataset works offline and requires no solver to inspect.

![Workspace comparison for the minimum Cp on the east, west, north and south walls and roof of the 32 × 28 m holdout.](images/pressure-benchmark-workspace.png)

## Reference results

All thirteen native cases passed Windforma's residual and final force/moment variation checks. The face tables contain 1,462 samples. Each metric below scores the four held-out buildings/winds across their five surfaces, giving 20 predictions per metric.

| Target | Four-neighbor MAE | Training-mean MAE | Four-neighbor RMSE | Largest absolute error |
| --- | ---: | ---: | ---: | ---: |
| Area-weighted mean Cp | 0.0315 | 0.1491 | 0.0426 | 0.0917 |
| Spatial minimum Cp | 0.0877 | 0.1543 | 0.1155 | 0.2645 |
| Spatial maximum Cp | 0.0695 | 0.1769 | 0.0882 | 0.1900 |

The largest miss was the north wall of the 32 × 28 m building at 67.5°. Its predicted minimum Cp was −0.3408 and the native minimum was −0.0764. This 0.2645 Cp difference matters when reading mean error as a guide to local suction. The dataset covers a single height, one mesh resolution and a limited range of rectangular footprints and inflow angles.

![Native versus predicted mean, minimum and maximum pressure coefficients for four held-out cases.](images/pressure-benchmark-holdout.png)

The reference measurements used one logical core of an AMD EPYC 9V74. Every native entry is one fresh solve and every surrogate entry is the median of five fresh Python processes, including training file reads.

| Case | Native wall time (s) | Surrogate wall time (ms) | Native peak RSS (MiB) | Surrogate peak RSS (MiB) |
| --- | ---: | ---: | ---: | ---: |
| d-225 | 57.31 | 74.3 | 126.7 | 15.4 |
| d-675 | 54.51 | 70.5 | 128.8 | 15.4 |
| e-225 | 60.42 | 77.1 | 127.2 | 15.4 |
| e-675 | 58.68 | 88.7 | 126.2 | 15.4 |

Native CFD computes the full flow and pressure fields. The surrogate computes fifteen scalar surface summaries per case. [Scores for all twenty held-out surfaces](../examples/benchmarks/pressure-surrogate-v1-scores.json)

## Frozen cases

| Split | Width × depth in metres | Wind from, clockwise from north | Cases |
| --- | --- | --- | ---: |
| Training | A 20 × 16, B 36 × 24, C 28 × 40 | 0°, 45°, 90° | 9 |
| Joint holdout | D 24 × 22, E 32 × 28 | 22.5°, 67.5° | 4 |

Case IDs combine the geometry letter and ten times the wind angle. For example, `d-225` is the 24 × 22 m prism at 22.5°. No test geometry, wind angle or face from a test case appears in training. The manifest was committed before evaluation. Test labels are public, so repeated tuning against them consumes the holdout. [Frozen split](../src/windforma/benchmark_assets/pressure-v1/split.json) · [Split commit](https://github.com/concrete-sangminlee/windforma/commit/29d8bad)

Each native CSV contains the facade name, local face index, centre in metres, area in m², gauge pressure in Pa and dimensionless Cp. The five surfaces are east, west, north, south and roof. The target mean weights each face by area. The minimum and maximum are the extremes across faces of that surface at the final steady iteration. Gust peaks, time histories and wind-tunnel measurements require separate evidence. [Face tables](../src/windforma/benchmark_assets/pressure-v1/faces)

## Score a model

```sh
windforma pressure-benchmark --export-data pressure-v1
windforma pressure-benchmark --baseline-csv > predictions.csv
windforma pressure-benchmark --predictions predictions.csv > scores.json
```

Fit a model using the nine training CSVs. Use the held-out dimensions, wind angle and surface names to write predictions in the same CSV format. Supply all 20 test case/surface pairs exactly once. The evaluator checks finite values and that minimum ≤ mean ≤ maximum. It returns MAE, RMSE, signed bias and maximum absolute error separately for each target, both overall and per case. Each case/surface pair contributes equal weight to the overall metrics. Positive bias means the surrogate predicts a larger Cp.

The reference predictor represents each case by log(width/height), log(depth/height), sin(wind angle) and cos(wind angle). It takes the four closest training cases in Euclidean distance and blends their values for the same named surface with inverse-squared distance weights. The comparison also scores the training-set average for each surface. The model and train/test IDs were fixed before the holdout results were collected. [Reference predictor commit](https://github.com/concrete-sangminlee/windforma/commit/152b713)

## Reproduce native fields and computational cost

The pinned OpenCFD OpenFOAM v2512 image solves steady incompressible k–ε RANS with a 20 m/s reference at 40 m, z₀ = 0.10 m and density 1.225 kg/m³. Each conformal multi-block mesh uses six cells per reference height, 800 SIMPLE iterations and one solver rank. Each receipt records the mesh count, screening result, final residual, force and moment variation, and SHA-256 of the input and complete face table. Solver screening assesses numerical behaviour on these meshes. Field measurements and grid refinement are needed to establish site-level pressure accuracy.

From a checkout with Windforma installed, Linux amd64, Docker and a C compiler supporting static linking, run the following commands with fresh output directories.

```sh
python scripts/check-pressure-reference.py runs/one-holdout --foam-launcher ./scripts/openfoam-docker
python scripts/reproduce-pressure-benchmark.py runs/native-pressure-v1 runs/rebuilt-pressure-v1
```

The first command checks the native mesh and screening status, individual face coordinates and areas, and a maximum absolute Cp difference of 0.001 against the published field. The second regenerates all thirteen cases, native face data and process measurements. Native mesh generation, mesh checks, solve and VTK export run once per case. Timing excludes image pull, container startup, case preparation and Python postprocessing. The baseline starts a fresh Python process, loads the training data, fits the interpolator and outputs all five surface predictions. Each test case has five cold-process measurements with the operating system file cache shared across runs. The harness verifies Linux boot identity, hardware and logical CPU affinity, then uses a monotonic clock and Linux `wait4` peak resident set size. Peak RSS measures the largest process in the command tree. Container-wide memory and energy are separate quantities. [Raw latency and memory observations](../src/windforma/benchmark_assets/pressure-v1/cost.json)
