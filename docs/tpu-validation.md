# Tokyo Polytechnic University aerodynamic benchmarks

The TPU Aerodynamic Database supplies wind-tunnel evidence for building pressures under different geometries, incident winds, and surroundings. Windforma tracks the experiment family, observation provenance and CFD numerical checks separately. This study compares facade mean pressure for one matched high-rise condition and inventories public derivative evidence for the two low-rise families. The official TPU host returned HTTP 403 from the study environment. [TPU Aerodynamic Database](https://db.wind.arch.t-kougei.ac.jp/aerodynamic/experiment/)

| TPU family | Evidence reviewed | Comparison coverage |
| --- | --- | --- |
| Isolated high-rise | T114_4 at 30°, four secondary-published tunnel facade means, tap-coordinate mapping, and 17 published CFD cases | Eight native OpenFOAM v2512 runs for facade-mean Cp |
| Isolated low-rise | Five public training caches derived from TPU tests, with unnormalized mean, standard deviation, skewness, and kurtosis targets | Statistical coverage and format review |
| Surrounded low-rise | SimCenter NonIsolatedLowRiseTPU event with two horizontal forces and one torsional moment | Processed load-series format and cadence review |

## High-rise T114_4

The tower dimensions are 0.10 × 0.10 × 0.40 m with a 10.998 m/s roof reference speed and 0.00125 m roughness length. The source tap coordinates map windward, right-sideward, leeward and left-sideward to the local west, south, east and north walls. A +30° rotation about vertical in a +X tunnel flow corresponds to wind from 300° in the building frame. The equivalent STL configuration uses wind from 270° in the domain frame. The native comparisons use the same tunnel values, with four walls weighted equally. [Published coefficients and CFD table](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/data/Numerical%20values.txt) · [Pinned tap coordinates](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/cases/tpu_case_realiz_mesh1/system/sampleDict)

| Windforma run | Cells | SIMPLE iterations | RMSE (Cp) | North Cp | Numerical checks |
| --- | ---: | ---: | ---: | ---: | --- |
| Oblique box, coarse | 92,910 | 650 | 0.4731 | +0.2045 | Review |
| Oblique box, fine | 748,732 | 850 | 0.4690 | +0.1809 | Passed |
| Wind-aligned STL, pilot | 21,255 | 750 | 0.3933 | +0.0244 | Passed |
| Wind-aligned STL, refined | 117,987 | 750 | 0.4417 | +0.1100 | Review |
| Published wind tunnel | | | | −0.6301 | |

The pilot reduced RMSE by 16.1% against the fine oblique box with 97.2% fewer cells. Domain orientation, mesh topology and run length differ. The recorded SIMPLE clock times for the aligned pilot and refined runs were 24 s and 149 s on two MPI ranks, excluding setup and result export. The north wall remained the dominant error, and the extra refinement increased RMSE. The refined run reduced target-wall y+ from a maximum of about 1,453 to 608, but its numerical screening still required review. A meshing failure for the refined configuration also exposed an exterior seed on a background cell boundary. Windforma now places that seed inside a cell above the scene.

The published CFD table gives equal-wall RMSE of 0.180–0.224 across six standard k–ε meshes, 0.157–0.190 across six realizable k–ε meshes, and 0.115–0.153 across five k–ω meshes. Those results use the publication's grids, solver controls and reference-pressure treatment. They provide leads for a turbulence-model comparison. [Published methods and pressure convention](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/cases/tpu_case_realiz_mesh1/report/main.tex)

The bundled workspace compares native mean wall pressures relative to the outlet gauge. As a pressure-reference sensitivity check, OpenFOAM sampled inlet-centerline pressure 0.5 mm inside the boundary at 13 heights from 0.002 to 0.400 m. Subtracting the interpolated inlet pressure at each wall face center gave RMSE 0.3761 for the pilot and 0.4215 for the refined case. The pilot's north coefficient shifted to −0.0233 against −0.6301. Use `benchmark-facade-means --building-frame-rotation-deg 30 --inlet-reference` with the OpenFOAM launcher to repeat the sensitivity check. The report saves the inlet probe line and sampled Cp profile. Comparison rejects mixtures of outlet-gauge and inlet-centerline results. The four matched observations support a facade-mean pilot only. The earlier area-mean comparison leaves tap distributions open. The tap study below adds the published mean fields. Correlation, peaks, spectra, load histories and uncertainty remain open.

### Same-mesh turbulence and roughness sensitivity

All runs below use the checked 21,255-cell mesh, 750 SIMPLE iterations, two MPI ranks and the same reference wind. The mesh fingerprints cover points, faces, cell ownership, neighbours and boundary. In the roughness tests, half of the reference roughness length (0.000625 m instead of 0.00125 m) was assigned to one boundary input at a time. Changing inlet roughness also changes the neutral ABL velocity and turbulence profiles while preserving the roof reference speed.

| Change from the aligned pilot | RMSE (Cp) | North Cp | Negative k in final 20 iterations | Numerical checks |
| --- | ---: | ---: | ---: | --- |
| k–ε baseline, limited linear | 0.3933 | +0.0244 | 0 | Passed |
| Ground roughness halved | 0.3898 | +0.0144 | 0 | Passed |
| Inlet roughness halved | 0.3915 | +0.0209 | 0 | Passed |
| k–ω SST, limited linear | 0.3424 | −0.0508 | 20 | Review |
| k–ω SST, upwind | 0.3420 | −0.0505 | 0 | Passed |

SST with upwind transport reduced the same-mesh mean-pressure RMSE by 13.1%. At fixed SST closure, upwind removed the late negative-k bounding events while changing RMSE by 0.00045 Cp. With inlet-centerline pressure subtraction, the SST upwind run gave RMSE 0.3279 and north Cp −0.0974 against the published −0.6301. This pressure basis uses the same 13-height probe definition as the aligned pilot's sensitivity check.

The native reflection audit replaced the +30° tower with its −30° reflection while keeping the +X tunnel inflow. It exchanged north/south Cp from +0.0244/−0.4735 to −0.4735/+0.0244 while leaving the west/east means within 0.00001 Cp. The pinned direction diagram, STL and tap coordinates support the +30° replay. The reflection tests pressure mapping under a changed wind bearing and stays outside the matched observation rankings. The remaining north–south discrepancy requires further pressure-field or experiment-coordinate evidence. [Pinned wind-direction diagram](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/report/figures/Wind_direction.png)

![Windforma comparing matched turbulence setups on the same TPU mesh](images/workspace-tpu-sensitivity.jpg)

### Replay and compare

Run these commands with Windforma installed and the Docker launcher or a compatible OpenFOAM environment available.

```bash
./scripts/check-tpu-facade-means --aligned runs/tpu-aligned
./scripts/check-tpu-facade-means --aligned-fine runs/tpu-aligned-fine

windforma compare-facade-means \
  "Aligned pilot=runs/tpu-aligned/facade-comparison.json" \
  "Aligned refined=runs/tpu-aligned-fine/facade-comparison.json" \
  > runs/facade-validation.json

windforma workspace --root runs
```

Open **Pressure validation** to see the workspace report, or open the bundled TPU example for all eight matched runs. The CLI checks matching observation hashes, datasets, wall sets, model dimensions, bearings and reference wind conditions. STL mapping records pressure-export provenance, enforces coverage and reports mapped-to-nominal wall area fractions.

Run the controlled sensitivity study to produce a workspace comparison and a separate wind-rotation audit.

```bash
./scripts/check-tpu-sensitivity runs/tpu-sensitivity runs/tpu-aligned/case
windforma workspace --root runs/tpu-sensitivity
```

Omit the optional solved case path to generate the aligned baseline. For another steady imported STL case, select the model and turbulence transport in **Mesh and solver settings** or copy its checked mesh from the command line.

```bash
windforma copy-stl-mesh runs/tpu-aligned/case --case runs/tpu-sst \
  --turbulence-model kOmegaSST --turbulence-advection upwind
windforma run-stl runs/tpu-sst --foam-launcher ./scripts/openfoam-docker
```

In the input TOML, the corresponding `[solver]` keys are `turbulence_model` and `turbulence_advection`. Steady imported STL summaries flag negative turbulence values before bounding during the final 20 iterations. In the workspace, open **Compare model settings** to see the two selected setups and whether the mesh fingerprints match.

## Compare the 400 published pressure taps

The pinned comparison includes a secondary table of 400 mean Cp values and associated coordinates, with 100 taps per vertical wall. Recomputing the four observed means reproduces the earlier published values to their displayed precision. The source reports a height-dependent freestream pressure reference. Windforma samples the checked OpenFOAM wall nearest each tap and subtracts its interpolated inlet-centerline pressure at the tap height. The distance limit is 5 mm at model scale. [Published coordinate and pressure table](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/cases/tpu_case_mesh1/tap_locations_3D.csv)

| SST upwind run | Cells | 400-tap RMSE | North tap RMSE | Maximum mesh projection offset |
| --- | ---: | ---: | ---: | ---: |
| Logarithmic inlet, pilot mesh | 21,255 | 0.3799 | 0.6114 | 2.422 mm |
| Power-law inlet, pilot mesh | 21,255 | 0.3752 | 0.6132 | 2.422 mm |
| Logarithmic inlet, refined mesh | 117,987 | 0.3696 | 0.6169 | 0.025 mm |
| Power-law inlet, refined mesh | 117,987 | 0.3664 | 0.6196 | 0.025 mm |

The power-law profile uses the published exponent 1/4, roof speed 10.998 m/s at 0.40 m and the unchanged neutral turbulence inlet. The best 400-tap RMSE fell 3.6% relative to the logarithmic pilot. On the refined power-law run, the north tap mean was −0.017 against −0.630 observed. Refinement reduced the maximum tap offset about 98-fold and slightly reduced the overall tap error. On the refined logarithmic run, north mean error remained positive in all height quarters (+0.534 to +0.673 Cp) and span strips (+0.538 to +0.704 Cp). The pilot's CFD north tap mean was −0.049 and its wall-area mean was −0.097. Both use the same reference method. Reporting both estimands keeps the tap layout and the full wall integration visible in the results.

![Pressure tap validation in Windforma showing north facade errors by elevation](images/workspace-tpu-tap-bands.jpg)

Download the cited CSV to `published-taps.csv` and keep the original coordinates. The converter checks the source SHA-256 and maps the face names to the Windforma frame. The example records aggregate results in the workspace package.

```bash
python scripts/prepare-tpu-tap-observations.py published-taps.csv > observations.csv
windforma benchmark-stl-tap-bands runs/tpu-sst observations.csv \
  --building-frame-rotation-deg 30 --max-distance-m 0.005 \
  --pressure-reference inlet-centerline --source 'Published TPU T114_4 tap means, 30 degrees' \
  --foam-launcher ./scripts/openfoam-docker > runs/tap-validation.json
```

To rerun the power-law case, start with the checked aligned pilot or refined mesh and use the velocity profile above.

```bash
windforma copy-stl-mesh runs/tpu-aligned-fine/case --case runs/tpu-sst-fine-power \
  --turbulence-model kOmegaSST --turbulence-advection upwind \
  --inlet-velocity-profile examples/benchmarks/tpu-t114-4-power-law.csv
windforma run-stl runs/tpu-sst-fine-power --foam-launcher ./scripts/openfoam-docker
```

Open **Pressure validation → Pressure tap validation**. The bundled examples show errors by wall height and span. To browse another comparison, save its JSON as `tap-validation.json` in the workspace root and choose **Open workspace report**.

## Low-rise evidence inventory

The isolated low-rise data are published training targets organized from TPU tests. The ranges below summarize the finite unnormalized target columns. The rows are model-coordinate-wind combinations. OS1_UM96 spans 96 geometries, eight roof pitches from 5° to 45°, and seven sampled angles from 0° to 90°. They should be matched to each case's roof pitch, geometry, bearing, pressure convention and face coordinates before a CFD error calculation. [Cache documentation and source files](https://github.com/HaifengWangResearchGroup/conditional_neural_network_wind_pressure_statistical_estimation_on_building_structures/tree/71e7dfcee145d0298b1e3ea8c661b2ab0308b11e)

| Cache | Finite rows | Target range |
| --- | ---: | --- |
| OS1_UM96, mean Cp | 149,688 | −2.448 to +1.039 |
| OS1_UM12, mean Cp | 17,920 | −2.304 to +0.933 |
| OS2_UM12, standard deviation | 17,920 | 0.0837 to 1.202 |
| OS3_UM12, skewness | 17,920 | −5.563 to +1.865 |
| OS4_UM12, kurtosis | 17,920 | 2.589 to 61.560 |

The surrounded low-rise SimCenter example contains 14,063 finite samples each in `Fx_1`, `Fy_1` and `Mz_1`, at 0.002861056 s spacing. The event declares kN, m and seconds. Its processed loads can be compared after establishing surroundings, scale, floor layout, loading axes and a compatible load reference. [Pinned SimCenter event](https://github.com/NHERI-SimCenter/SimCenterBackendApplications/blob/935d0961cccaad14be5e226c3ca8301425e4c08e/modules/createEVENT/NonisolatedLowRiseTPU/event.json)

## Inspect locally held TPU pressure records

The optional `tpu` extra reads MATLAB v5 through v7.2 files following the SimCenter layout for the three reviewed families. Windforma preserves tap IDs, unfolded surface coordinates, face codes, dimensions in the source units and the native incidence-angle field. Confirm units, orientation and the mapping to 3D CFD coordinates with the experiment documentation before comparing taps. Sample extrema describe the supplied record length. [Pinned SimCenter readers](https://github.com/NHERI-SimCenter/SimCenterBackendApplications/tree/935d0961cccaad14be5e226c3ca8301425e4c08e/modules/createEVENT)

```bash
python -m pip install '.[tpu]'
windforma inspect-tpu-mat /path/to/run.mat --family high-rise > tpu-statistics.json
python scripts/benchmark-tpu-statistics.py
```

The reader reports file SHA-256, cadence, per-tap Cp means, RMS fluctuations and sample extrema. It reduces tap blocks with float64 accumulation while retaining the source matrix dtype. On a synthetic 32,768 × 500 float32 MAT record, the median across five timings was 0.102 s including hashing and file loading, versus 2.24 s for independent scalar reductions on an in-memory matrix. The measured ratio was 21.9×. The largest absolute difference among 2,000 statistics was 3.7 × 10⁻¹⁵. Raw TPU files and third-party derivative datasets are referenced by source.
