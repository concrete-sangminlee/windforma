# Tokyo Polytechnic University aerodynamic benchmarks

The TPU Aerodynamic Database supplies wind-tunnel evidence for building pressures under different geometries, incident winds, and surroundings. Windforma tracks the experiment family, observation provenance and CFD numerical checks separately. This study compares facade mean pressure for one matched high-rise condition and inventories public derivative evidence for the two low-rise families. The official TPU host returned HTTP 403 from the study environment. [TPU Aerodynamic Database](https://db.wind.arch.t-kougei.ac.jp/aerodynamic/experiment/)

| TPU family | Evidence reviewed | Comparison coverage |
| --- | --- | --- |
| Isolated high-rise | T114_4 at 30°, four secondary-published tunnel facade means, tap-coordinate mapping, and 17 published CFD cases | Four native OpenFOAM v2512 runs for facade-mean Cp |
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

The bundled workspace compares native mean wall pressures relative to the outlet gauge. As a pressure-reference sensitivity check, OpenFOAM sampled inlet-centerline pressure 0.5 mm inside the boundary at 13 heights from 0.002 to 0.400 m. Subtracting the interpolated inlet pressure at each wall face center gave RMSE 0.3761 for the pilot and 0.4215 for the refined case. The pilot's north coefficient shifted to −0.0233 against −0.6301. Use `benchmark-facade-means --building-frame-rotation-deg 30 --inlet-reference` with the OpenFOAM launcher to repeat the sensitivity check. The report saves the inlet probe line and sampled Cp profile. Comparison rejects mixtures of outlet-gauge and inlet-centerline results. The four matched observations support a facade-mean pilot only. Tap distributions, correlation, peaks, spectra, load histories and uncertainty remain open.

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

Open **Pressure validation** to see the workspace report, or open the bundled TPU example for all four runs. The CLI checks matching observation hashes, datasets, wall sets, model dimensions, bearings and reference wind conditions. STL mapping records pressure-export provenance, enforces coverage and reports mapped-to-nominal wall area fractions.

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
