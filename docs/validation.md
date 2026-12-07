# CFD validation

For the 45° tower, compare static displacement, modal frequencies and signed transient drift under the audited pressure loads. The response guide records the assumptions, the failed coarse time step and the passing refined result. [Building response verification](building-response.md)

Record the solver build and observed MPI rank count from `summary.json`. Case file SHA-256 values describe the files present when the report was generated.

Use the example case to verify case generation, the OpenFOAM run, and extraction of surface pressures, forces, and moments. The report includes the measured mesh non-orthogonality, aspect ratio, skewness, and cell-volume range from `checkMesh`. New solves record minimum, mean, and maximum wall y+ for the ground, facades, and roof. Compare the reported values with the wall treatment in the case. Earlier solves can still be reported, with unavailable y+ statistics shown as null. The convergence history also retains OpenFOAM continuity error diagnostics for the last pressure correction in each SIMPLE iteration. The numerical checks cover the final SIMPLE residuals, load variation in the final 20 iterations, and agreement between integrated exported surface pressures and the OpenFOAM pressure loads. Each facade and roof entry also reports its pressure force and moment about the building base center. These contributions sum to the Python-integrated pressure loads.

```bash
windforma run examples/box.toml --case runs/box-reference \
  --foam-launcher ./scripts/openfoam-docker --require-converged

mkdir -p runs
sed -e 's/cells_per_height = 8/cells_per_height = 12/' \
    -e 's/iterations = 400/iterations = 480/' \
    examples/box.toml > runs/box-refined.toml
windforma run runs/box-refined.toml --case runs/box-refined \
  --foam-launcher ./scripts/openfoam-docker --require-converged
windforma compare runs/box-reference runs/box-refined
```

The public pressure surrogate benchmark uses Windforma-generated CFD labels with fixed joint geometry and angle holdouts. [Native field reproduction and surrogate error](pressure-benchmark.md)

## Recorded example

OpenCFD OpenFOAM v2512, two MPI ranks, 20 × 15 × 40 m building, 270° wind, reference speed 20 m/s at 40 m, roughness length 0.1 m, and density 1.225 kg/m³.

| Cells | SIMPLE iterations | Along-wind force | Overturning moment |
| ---: | ---: | ---: | ---: |
| 34,617 | 400 | 135.98 kN | 3.107 MN·m |
| 120,800 | 480 | 144.65 kN | 3.345 MN·m |

Both runs passed the numerical checks. Refinement increased the along-wind force by 6.4% and the overturning moment by 7.6%, so grid independence remains open. These values are references for reproducing the implementation. Physical validation requires measured data at matched conditions.

## Three-grid diagnostics

After solving three cases for the same building and wind, use `windforma grid-study CASE_A CASE_B CASE_C`. The cases must pass numerical screening and have the same domain volume and wall spacing settings. The report orders them using the domain-volume-equivalent cell size and reports the measured refinement ratios, fitted order, Richardson extrapolation, and fine-grid GCI when a positive monotonic fit exists. A non-monotonic or unresolved sequence has no uncertainty estimate.

For the recorded example, add a third case at `cells_per_height = 6` and 400 iterations. The 15,100-cell case passed numerical screening. The sequence produces estimated fine-grid GCI values of 4.8% for along-wind force and 7.7% for overturning moment. These are preliminary discretization estimates for this sequence.

Use this diagnostic with systematically refined, geometrically similar grids in the asymptotic range. Check refinement ratios and near-wall resolution before interpreting the estimate. The method follows the power-law error model described by [Celik et al.](https://doi.org/10.1115/1.2960953).

## First-cell spacing

Set `solver.ground_first_cell_m` and `solver.roof_first_cell_m` to size the first vertical cells above ground and above the roof. The solver retains the existing cell counts and redistributes vertical spacing geometrically across each corresponding block. The spacing carries across the full horizontal extent of each block. These settings leave horizontal spacing at the vertical facades unchanged.

Compare maximum aspect ratio, wall y+, loads, and convergence when changing these settings. For the 8-cells-per-height example, the baseline first ground cell is 5 m high. The default first roof cell is set by the fixed expansion of the upper domain. In a repeat run with ground and roof first-cell heights of 1.0 m and 1.25 m, respectively, OpenFOAM produced those spacings. The reported mean y+ decreased from 226,092 to 44,174 on the ground and from 415,729 to 76,647 on the roof. The maximum aspect ratio was 30.4. Results remain sensitive to wall resolution.

The `solver.facade_first_cell_m` setting specifies the first horizontal cell width adjacent to each of the four vertical facades. The horizontal grading extends through the full depth of each conformal block. Use it independently or together with the vertical settings and compare the resulting aspect ratios, y+, and loads. With the stated vertical settings and a 1.5 m facade first-cell width, OpenFOAM produced the requested width on all four facades. Mean wall y+ on the west facade decreased from 330,003 to 109,153 and the maximum aspect ratio increased to 54.1.

## Benchmark work

1. Run an empty-domain case to compare the incoming and downstream mean velocity and turbulence profiles at the intended building location.
2. Select a published isolated-building wind-tunnel dataset with documented geometry, inflow, reference height, reference pressure, and tap positions. Record the dataset source and terms.
3. Match the setup and compare pressure coefficients at the measured taps and available global force and moment coefficients. Report uncertainty in both the measurements and the model comparison.
4. Run at least three systematically refined meshes and record the mesh metrics, wall treatment, and changes in the quantities of interest. Report the remaining sensitivity and any differences between wind directions.

In the baseline 34,617-cell case, the reported wall y+ range spans approximately 130,000 to 464,000. Treat the baseline as a reproducibility case. Assess the wall-model and mesh sensitivity separately before accepting the loads.

The current steady RANS workflow produces mean loads. Peak cladding pressures, fluctuating structural loads, and code-based design checks require dedicated methods and validation.

## Sample pressure-tap locations

Prepare a CSV with `id,facade,x_m,y_m,z_m` columns in Windforma's east, north, and up coordinates. Specify the named facade, including `roof` for roof taps. Sample the CFD field with:

```bash
windforma sample-pressure runs/box-reference examples/pressure_taps.csv > sampled-pressure.json
```

The result uses the cell pressure at an interior tap. If a tap meets a shared edge, the sampler returns an area-weighted average of the adjoining cells and reports the number of cells used. Taps outside the declared facade are rejected. Match reference pressure and speed definitions before comparing the sampled coefficients with measurements.

Add an `observed_cp` column with measured mean pressure coefficients to calculate signed residuals (computed minus measured), bias, MAE, and RMSE across the taps.

```bash
windforma benchmark-pressure runs/box-reference measured-taps.csv > benchmark.json
```

The comparison weights all taps equally and records the SHA-256 of the supplied CSV. Confirm the measurement basis and coordinate alignment before interpreting these metrics.

In the browser, open a solved case and choose **Pressure taps**. Upload metre-scale tap coordinates in the building frame. For STL cases provide the maximum accepted distance from a tap to the checked wall. The form displays signed pressures and coefficients and can download the full JSON with the upload fingerprint.

For a tap-by-tap comparison, include `observed_cp` and select the observation dataset type and citation. The browser shows modeled and observed coefficients, signed errors and aggregate bias, MAE and RMSE. The JSON records the selected dataset type, native CFD screening status and solver summary fingerprint.

## Compare observed facade-area mean pressures

Supply a CSV with `facade` and `observed_area_mean_cp` columns when the source reports area-averaged coefficients for whole facades. Use `east`, `west`, `north`, `south` or `roof` in the Windforma building frame. Match the observation wind direction and reference dynamic pressure before comparing.

```bash
windforma benchmark-facade-means runs/box-reference facade-observations.csv \
  --source 'Published measurement citation' --dataset-kind wind_tunnel > facade-comparison.json
```

The report compares each observed value with the native area-weighted mean of that facade. Bias, MAE, and RMSE give equal weight to the supplied facades. The report records numerical screening and fingerprints the CFD summary, case inputs and observation CSV. Use pressure-tap benchmarking when the source supplies individual tap observations.

### TPU T114_4 high-rise pilot

```bash
./scripts/check-tpu-facade-means runs/tpu-t114-4
./scripts/check-tpu-facade-means --fine runs/tpu-t114-4-fine
```

The example uses four wind-tunnel area means reported in a secondary comparison for the 0.10 × 0.10 × 0.40 m T114_4 tower. The published tap coordinates place the rotated model at 30° to the tunnel axis. For the unrotated Windforma case this corresponds to wind from 300°, with the source windward, right-sideward, leeward and left-sideward faces mapped to west, south, east and north. The example uses the reported 10.998 m/s roof reference speed with a neutral logarithmic inlet and wind-relative domain margins. The published study uses a rotated model in its own domain. The benchmark scope is four secondary-reported mean values. [Pinned facade means](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/data/Numerical%20values.txt) · [Geometry, reference wind and computational conditions](https://github.com/Olajide-Badejo/openfoam-cfd-validation/blob/ff8ac14bb1edc1d38ccdc204ddfa89523561daf2/cases/tpu_case_realiz_mesh1/report/main.tex)

OpenFOAM v2512 produced the following results on two meshes. Both runs used two MPI ranks. The iteration budget increased on the finer mesh, so the comparison combines a resolution change with a solver run-length change.

| Mesh cells | Iterations | Facade-mean Cp RMSE | Numerical screening | Windward y+ |
| ---: | ---: | ---: | --- | ---: |
| 92,910 | 650 | 0.473 | Review required | 949–1,901 |
| 748,732 | 850 | 0.469 | Passed | 527–1,260 |

The coarse run's final pressure residual was 0.00299 against the numerical limit of 0.0001. The finer mesh still predicted north-face Cp +0.181 against the reported −0.630. The solver passed its numerical checks while leaving a large facade pressure discrepancy. The adopted domain, wall resolution and inlet require further comparison with primary experimental conditions before pressure qualification.

Wind-aligned STL experiments, the published turbulence-model comparison, low-rise evidence inventory, and reproducible MAT format inspection are documented in the [TPU benchmark review](tpu-validation.md). Open **Pressure validation** in the workspace to compare the four native runs.

## Integrate facade pressure by height

```bash
windforma pressure-bands runs/box-reference --edges 0 10 20 30 40 > bands.json
```

Edges are in metres and span all wall heights. The command clips each vertical face at band boundaries, integrates the pressure over the clipped area, and calculates moments about the building base center. The bands cover the four vertical facades. The roof and viscous forces are available separately in the case summary.

## Change computational domain extents

The optional domain section defines clearance from the corresponding building face in units of building height.

```toml
[domain]
upstream_h = 5
downstream_h = 15
lateral_h = 5
above_roof_h = 5
```

For oblique winds, the upstream and downstream distances apply along both horizontal axes with a nonzero wind component. A perpendicular axis uses the lateral distances. Changing domain extents also changes the nominal resolution blocks outside the building. Compare runs at fixed wall spacing and verify mesh resolution and wake clearance when interpreting domain sensitivity.

The domain report records the measured mesh bounding box and clearances. Its projected inlet blockage is the projected building area divided by the sum of the upstream outer face areas projected normal to the wind. For oblique winds this is a geometry diagnostic. Inspect domain and wake sensitivity separately.

## Prepare a wind-direction study

```bash
windforma prepare-directions examples/box.toml --study runs/directional --angles 0 45 90 180 270
```

Each angle is a wind-from azimuth in degrees. Each case has its own mesh dictionaries and a snapshot of the input settings. The relative paths and expected cell counts are recorded in `study.json` after preparation succeeds. For example, run the case for the first angle manually by passing its ranks to the generated script, then regenerate the report:

```bash
./scripts/openfoam-docker runs/directional/case-001 bash run-openfoam.sh 2
windforma report runs/directional/case-001 --require-converged
```

Run a prepared study in order with:

```bash
windforma run-directions runs/directional --foam-launcher ./scripts/openfoam-docker --require-converged
```

The runner revalidates and regenerates completed reports and runs cases with no existing solver output. If a case was interrupted or failed, preserve its diagnostics and prepare a new study. If OpenFOAM finished successfully and only the report was missing, regenerate it with `windforma report` before resuming.

```bash
windforma direction-envelope runs/directional --require-converged > directional-loads.json
```

The envelope gives signed minima and maxima, with their governing directions, for the sampled global loads and wind-axis forces. It also records the numerical screening status for each direction. Increase directional resolution around extrema before interpreting governing directions for design.

For cladding locations, evaluate the same tap coordinates in every solved direction:

```bash
windforma pressure-envelope runs/directional examples/pressure_taps.csv --require-converged
```

The output retains each sampled mean pressure coefficient and identifies which sampled directions produced the largest suction and pressure. Transient or peak pressures require separate modeling and validation.

## Check the input atmospheric boundary layer

```bash
windforma inlet-profile examples/box.toml --heights 0 10 20 40 80
```

The command evaluates the neutral logarithmic mean velocity and associated turbulence quantities prescribed at the inlet. Check that the reference speed, height and roughness match the benchmark. Use sampled downstream OpenFOAM fields to assess how the profile develops across the domain.

Set `solver.kinematic_viscosity_m2_s` when the fluid or physical scale calls
for a different viscosity. The default is `1.5e-5 m²/s`. Reports give the
Reynolds number based on the reference speed and the building height.

The `solver` table can set `non_orthogonal_correctors`,
`pressure_relaxation`, `velocity_relaxation`, and `turbulence_relaxation`.
The default number of correctors is zero for box and empty-domain meshes
and one for imported meshes. The relaxation factors default to 0.25 for
pressure and 0.55 for velocity and turbulence. Each case report records
the effective settings.

`wind.roughness_length_m` defines the incoming profile. Set the optional
`wind.ground_roughness_length_m` to model a different uniform terrain within
the domain. OpenFOAM uses it in the ground `atmNutkWallFunction`. By default,
the ground uses the incoming profile's roughness length.

New runs automatically export the final inlet boundary fields and write the comparison to `summary.json` under `inlet_audit`. For an older case, export the final patch or use an existing inlet VTP with the standalone audit.

```bash
./scripts/openfoam-docker runs/box-reference foamToVTK -latestTime -ascii -no-internal -no-point-data \
  -patches '(inlet)' -fields '(U k epsilon)' -name ABL-VTK
windforma audit-inlet runs/box-reference "$(find runs/box-reference/ABL-VTK -name inlet.vtp)"
```

`windforma audit-inlet-flux runs/box-reference` integrates the exported face
velocities into signed inlet flow. It compares the result with the prescribed
face-centre velocities and integrates the continuous log profile over each
vertical face. For snapped near-horizontal edges, the continuous integral
uses the mean edge heights and linearly varying face width.

New solves export final inlet and outlet velocities. Use
`windforma audit-open-boundary-flux runs/box-reference` to integrate signed
flow from each patch, inspect inward and outward faces, and measure the net
outflow as a percentage of the total inflow. This diagnostic uses face
velocities exported to VTK.

New runs also write OpenFOAM's native `sum(phi)` on each open patch at the
final iteration. The same audit reports the native imbalance and the
difference between native flux and the velocity-based estimate on each
patch. The native flux is the quantity used in the solver's continuity
equation. Older runs with velocity exports can still report the integrated
velocity balance.

For imported cases, `qualify-stl` can apply project limits on the absolute
value of these percentages. The requested criteria are evaluated independently.

```toml
[flow_balance]
max_native_imbalance_percent = 0.001
max_velocity_imbalance_percent = 0.1
max_inlet_sampling_error_percent = 0.01
max_inlet_quadrature_error_percent = 0.5
```

The audit compares velocity vectors, turbulent kinetic energy and dissipation at the inlet face centers. It reports maximum errors and area-weighted RMSE values. The inlet agreement leaves downstream profile preservation open.

## Solve an empty atmospheric boundary-layer domain

For a georeferenced ground wall, reproduce the three-case check with a scalar control, uniform raster and roughness step. [Spatial roughness and downstream response](ground-roughness.md)

```bash
windforma run-abl examples/box.toml --case runs/empty-abl \
    --foam-launcher ./scripts/openfoam-docker --require-converged
```

The case retains the box study's domain limits, rough ground, and mesh layout. The building volume becomes fluid and there are no building forces. The separate `abl-summary.json` records the residual and continuity diagnostics and checks the inlet fields. An inlet agreement and a converged solve leave the downstream profile to be checked separately.

Sample the final empty-domain flow at streamwise stations. Station fractions run from the inlet towards the outlet along the wind-aligned line through the building's original center.

```bash
windforma sample-abl runs/empty-abl --fractions 0.1 0.4 0.75 --heights 5 10 20 40 80 \
    --foam-launcher ./scripts/openfoam-docker > empty-abl-profiles.json
```

The output records velocity vectors, turbulent kinetic energy, and dissipation at each location. The OpenFOAM probe dictionary, raw values, and command log are retained in a uniquely named `postProcessing` subdirectory.

Check the sampled downstream profiles against the prescribed inlet at the same heights.

```bash
windforma audit-abl runs/empty-abl empty-abl-profiles.json
```

Velocity errors are vector differences normalized by the specified reference wind speed. Turbulence errors are relative to the prescribed local values. Use `--max-speed-error-percent` to apply a project-specific velocity tolerance. If that tolerance is exceeded, the report is printed and the command returns exit status 2. A passing tolerance applies only to the sampled locations and fields.

To test an equilibrium neutral ABL coefficient combination, set `solver.equilibrium_abl_diffusion = true`. This explicitly selects the k–ε coefficients Cμ = 0.09, C1 = 1.44 and C2 = 1.92, and sets `sigmaEps` to κ² / (√Cμ × (C2 − C1)), about 1.16736. The value follows from balancing diffusion and the k–ε source terms for the analytical neutral profile. The choice is optional. Compare empty-domain drift and building loads before using it for a project because the wall treatment, upper boundary and mesh still affect the developing flow.

Compare two cases prepared with the same wind, reference building and domain by sampling both at identical points.

```bash
windforma compare-abl runs/empty-abl baseline-profiles.json runs/empty-equilibrium candidate-profiles.json
```

The comparison reports changes in maximum velocity error and station RMS errors, along with the numerical screening status of both solves.

For a terrain experiment, run both cases with the same settings and probe
coordinates and vary `wind.ground_roughness_length_m`. Add
`--vary-ground-roughness` to `compare-abl` to get the signed velocity,
turbulent kinetic energy, and dissipation changes at each matched probe.

CI runs the empty-domain example as a regression check. It audits 15 locations and checks a 5% velocity-vector error bound relative to the reference speed for that particular example. Project acceptance still depends on the applicable benchmark, fields, and probe locations.

## Inspect imported geometry

```bash
windforma inspect-stl building.stl --scale-to-metres 0.001
```

Choose the conversion from the CAD file's exported units, for example 0.001 for millimetres. Inspection reports the converted bounds and area, triangle count, and zero-area triangles. STL surface contents do not encode their units.

```bash
windforma check-stl building.stl --scale-to-metres 0.001
```

This check uses exact vertex coordinates to find open or nonmanifold edges, inconsistent winding, pinched vertices, duplicate faces and closed component volumes. It returns exit status 2 when the shells fail those checks or lack positive signed volumes. Geometric self-intersections require a separate check.

For a closed, outward-wound surface, create an OpenFOAM-ready STL in metres:

```bash
windforma normalize-stl building.stl --scale-to-metres 0.001 --output building-metres.stl
```

The origin is shifted to the horizontal bounding-box center and lowest surface elevation. The tool recomputes facet normals without changing winding and reports the origin shift and file digests. The output path must be new.

Install the optional geometry tools to measure the wind-facing silhouette of a
closed STL at specified wind directions.

```bash
python -m pip install '.[geometry]'
windforma project-stl examples/geometry/trapezoid.stl --scale-to-metres 1 --angles 45 135 270
```

The projected area is the union of the triangles in the plane normal to the
wind. The report includes crosswind and vertical spans and the bounding
rectangle area so that the silhouette can be used as a reference dimension.

When tap coordinates use the same origin and units as the source STL, save the
normalization report and apply it to the taps:

```bash
windforma normalize-stl building.stl --scale-to-metres 0.001 --output building-metres.stl > transform.json
windforma normalize-stl-taps taps-source.csv transform.json --output taps-metres.csv
```

The input columns are `id,x,y,z` in source units. The output has `id,x_m,y_m,z_m`
in the normalized geometry frame and preserves `observed_cp` when supplied.

Run OpenFOAM's geometric checks on the normalized surface:

```bash
windforma check-stl-native building-metres.stl \
  --foam-launcher ./scripts/openfoam-docker --log surface-check.log
```

This combines the Python topology checks with OpenFOAM's checks for illegal triangles, closed edges, and self-intersections. The OpenFOAM build is recorded in the report. The source STL is copied into a temporary working directory for the native check, and the original file is preserved.

## Mesh an imported STL

```bash
windforma mesh-stl examples/box.toml building-metres.stl --case runs/cad-mesh \
  --refinement-level 2 --foam-launcher ./scripts/openfoam-docker
```

The command derives the building extents from the normalized STL and uses the supplied wind, domain and nominal resolution. OpenFOAM checks surface geometry, creates a single-block background, retains the exterior around the STL, snaps the fluid mesh and runs `checkMesh`. Logs and the mesh are retained in the case. First-cell options from the structured box solver do not set boundary layers for this mesh.

```bash
windforma report-stl-mesh runs/cad-mesh
```

The mesh report checks for a single connected fluid region and the expected nonempty inlet, outlet, ground, top, and building patches. It estimates the excluded volume from the outer mesh bounds minus the fluid cell volumes and compares it with the STL solid volume. Use this check to detect missing solids and geometry loss. Small volume differences alone do not establish surface accuracy.

## Solve the imported mesh

Use `mesh-stl --context-stl surrounding.stl` to include nearby buildings as
additional walls. The context STL uses metres in the already normalized
target coordinate frame. The combined scene is checked for surface
intersections. OpenFOAM applies wall conditions to both surfaces, and the
target building's pressure and force reports continue to use its own patch.
The mesh audit lists the context volume and checks excluded volume against
the entire scene.

`--context-refinement-level` controls the surrounding surface resolution
independently of the target in `mesh-stl` and `prepare-stl-directions`.
It defaults to the target refinement level. Mesh reports record the level
and the realized wall face count for both patches.

New surrounded solves also save a separate pressure and force history for
the context patch. Run `audit-stl-pressure CASE --patch context` to integrate
the context's wall pressure and compare its force and moment with the native
OpenFOAM result. The target and context have separate pressure tables.

When both STL files were created in a shared CAD frame, first normalize the
target with `normalize-stl` and save its JSON report. Then use
`normalize-stl-context neighbors.stl transform.json --output neighbors-metres.stl`
to apply that exact scale and origin to the surroundings. This keeps their
position relative to the target building.

`prepare-stl-directions --context-stl surrounding.stl` retains the same
surrounding geometry as the wind angle changes. The study verifies the
context checksum before running or combining results from its cases.

`run-stl-directions --angles 90 270` runs or refreshes only those prepared
directions, in the order requested. The convergence exit status applies
to the selected cases. Run `status-stl-directions` to review the full study.

Use `compare-stl BASELINE CANDIDATE --context-experiment` to compare two
scenes with the same target STL, wind, domain, meshing controls, solver
settings, and OpenFOAM build. The report identifies the changed context
and lists the separate pressure, viscous, and total force and moment
changes in each axis. The mesh is generated for each scene.

Use `compare-stl-context-studies BASELINE_STUDY CANDIDATE_STUDY` to run that
comparison at each common solved wind direction. Both studies must contain
the same angles. The report identifies the largest and smallest signed
changes in along-wind force and overturning moment across the sampled winds.

`compare-stl-context-pressure BASELINE CANDIDATE TAPS --max-distance-m 0.2`
compares cladding pressure at the same target coordinates in two matched
scenes. The report gives Cp and Pa changes and records how each coordinate
was assigned to the baseline and candidate wall meshes.

Reuse saved site probes with `compare-stl-context-flow BASELINE BASELINE_PROBES CANDIDATE CANDIDATE_PROBES`.
The probe reports must come from `sample-stl-flow` on the selected runs and
use the same point coordinates. The comparison gives signed changes in
mean speed, along-wind velocity, pressure, and turbulence at each point.

```bash
windforma run-stl runs/cad-mesh --foam-launcher ./scripts/openfoam-docker --require-converged
```

Run this on a fresh imported fluid mesh. It preserves the mesh and applies the neutral inlet, rough ground, and a smooth wall condition on the imported building. The solver writes total, pressure, and viscous force and moment contributions, a convergence history, and an imported-wall pressure VTP. The numerical screening scale uses the projected bounding box area and does not characterize the exact projected area of a general shape.

```bash
windforma audit-stl-pressure runs/cad-mesh
```

The command writes face pressures, oriented area vectors, force and moment contributions to `building_pressure.csv`. It compares the integrated pressure loads with the OpenFOAM force object, using the projected bounding-box area for normalization. It returns exit status 2 if the integration check fails.

Sample local pressure using `id,x_m,y_m,z_m` in the normalized model coordinates:

```bash
windforma sample-stl-pressure runs/cad-mesh examples/geometry/trapezoid-taps.csv --max-distance-m 0.2
```

Each sample reports the selected exported face, point-to-wall distance, pressure
in Pa, and pressure coefficient. Windforma treats the face interior as planar
and uses the nearest edge when the projection is outside the polygon. Pressure
is constant within each face. The distance limit applies to every tap.

Use volume probes to sample the solved flow around an imported building in
the same normalized coordinates. Supply `id,x_m,y_m,z_m` for points inside
the fluid domain.

```bash
windforma sample-stl-flow runs/cad-mesh examples/geometry/trapezoid-flow-points.csv \
  --foam-launcher ./scripts/openfoam-docker
```

OpenFOAM uses `cellPoint` interpolation on the latest saved fields. The
report contains velocity, mean speed relative to the inlet reference speed,
gauge pressure, and turbulence quantities. The raw probes and OpenFOAM log
are retained under the case's `postProcessing` directory.

Add `observed_cp` to the tap CSV to compare simulated and observed pressure:

```bash
windforma benchmark-stl-pressure runs/cad-mesh observations.csv --max-distance-m 0.2 --maximum-rmse-cp 0.1
```

The observations should use the case wind direction, mean pressure convention,
and reference dynamic pressure. The report includes the signed Cp residual
for each tap, bias, MAE, RMSE, and the observation file checksum. Exit status 2
means the optional project RMSE limit was exceeded.

Use `--metadata observations.toml` to check the dataset and case before
computing errors. For example, the following schema describes a synthetic
fixture. Use the actual file hashes and case reference conditions for each
dataset.

```toml
schema_version = 1

[dataset]
kind = "synthetic"
source = "Windforma synthetic smoke-test values"
csv_sha256 = "<SHA-256 of observations.csv>"

[conditions]
canonical_stl_sha256 = "<SHA-256 of the case's constant/triSurface/building.stl>"
coordinate_frame = "normalized_building_metres"
cp_definition = "mean_gauge_pressure_over_reference_dynamic_pressure"
wind_from_deg = 270.0
reference_height_m = 40.0
```

Metadata records the source's declared conditions. The benchmark checks their
compatibility with the simulation, and the dataset source documents how the
observations were obtained.

`run-stl` now includes the pressure integration cross-check and ground/building y+ statistics in the summary. To regenerate them from a completed solve:

```bash
windforma report-stl runs/cad-mesh --require-converged
```

Pressure integration mismatch marks the report for review. Wall y+ is reported for diagnosis and still needs to be assessed against the chosen wall treatment.

Use `archive-stl-case CASE --output case.zip` to package a solved case's
inputs, mesh, final fields, and reports into one portable archive. It
checks the mesh and execution snapshots against the archived files before
publishing the ZIP. `verify-stl-archive case.zip` verifies its inventory
and checksums without extracting it. After extraction, `report-stl` can
regenerate the case report from its mesh, logs, and surface exports.

```bash
windforma stl-pressure-bands runs/cad-mesh --edges -1 10 20 30 41
```

For imported geometry, the requested heights must cover the snapped wall's actual elevation range. The command clips each polygon's triangles at the band boundaries and allocates the parent-face pressure using signed area projected onto its normal. This preserves the integrated pressure resultant and base moment across the bands. Horizontal faces on an interior band boundary are assigned to the band immediately above it.

Calculate the external pressure resultant carried above structural elevations
with `windforma stl-section-loads runs/cad-mesh --elevations 0 10 20 30`.
Each moment is about `(x, y, z)` at the section elevation. The default
horizontal reference is the normalized building origin. Use
`--reference-xy-m X Y` for a different structural axis. The resultant
includes pressure acting at or above the requested elevation.

Use `windforma stl-section-envelope runs/cad-directions --elevations 0 10 20 30`
to find the sampled winds governing each section component, horizontal
force, overturning moment, and torsion. Each wind sample preserves its full
set of coincident forces and moments for structural load combinations.

Use `windforma stl-story-loads runs/cad-mesh examples/geometry/trapezoid-stories.csv`
to transfer wall pressures to structural nodes. Each CSV row specifies a
named tributary elevation band and the node's normalized `x,y,z` coordinates.
The bands must cover the wall and share contiguous boundaries. The report
gives the applied force and the couple about each node, then reconstructs
the total force and origin moment for comparison against the pressure audit.

Export coherent directional load cases for a structural model with
`windforma export-stl-story-loads runs/cad-directions examples/geometry/trapezoid-stories.csv --output loads.csv --require-converged`.
The CSV contains a load case ID for each wind direction and six simultaneous
force and couple components for each node, in N and N·m. The export checks
conservation in every direction and reports the input and output checksums.

Use `compare-stl-context-stories BASELINE CANDIDATE SCHEDULE` to compare the
same structural nodes before and after a change in surrounding geometry.
It gives the force and couple changes for each node and checks that they
recover the full change in target pressure force and origin moment.

The CI fixture `examples/geometry/trapezoid.stl` is a grounded trapezoidal prism with a 10,200 m³ solid volume. CI tests mesh generation and numerical screening, verifies the excluded volume within 1% for this fixture, and checks both pressure integration and height-band export.

For a local wake refinement study, add `--wake-length-h 4 --wake-level 1` to `mesh-stl`. The region sweeps the building bounding box downstream by four building heights, with a lateral margin. For oblique winds the axis-aligned region is larger than the swept shape. The exact refinement box is recorded in `stl-mesh.json`. Compare mesh resolution and solution quantities before selecting a refinement level.

Reuse an existing, validated imported mesh for a solver experiment with a new rank or iteration count:

```bash
windforma copy-stl-mesh runs/cad-mesh --case runs/cad-serial --ranks 1
windforma run-stl runs/cad-serial --foam-launcher ./scripts/openfoam-docker --require-converged
```

The copy carries the mesh, preparation files, and mesh diagnostics. It leaves the source case intact and starts without its fields, solver outputs, or processor directories.

Use explicitly defined reference dimensions to report dimensionless imported-building loads:

```bash
windforma stl-coefficients runs/cad-mesh --reference-area-m2 600 --reference-length-m 40
```

The report uses the case reference dynamic pressure, the specified area, and the specified moment arm. The building height is the default moment reference length. It includes both total and pressure/viscous contributions and identifies the source summary by checksum.

To use the directional projected area, install `.[geometry]` and set
`--reference-area-from-silhouette` in place of `--reference-area-m2`. The
coefficient report records the projection, wind angle, and STL checksum from
the solved case. This keeps the choice of reference area explicit in the results.

Use `windforma audit-stl-blockage runs/cad-mesh --maximum-blockage-percent 1`
to divide the building silhouette area by the area of the exported inlet
projected normal to the wind. The report compares the measured inlet area
with the outer-domain estimate from `checkMesh` and records the project limit.
This command uses the geometry extra and a completed inlet export.

For surrounding-building cases it also computes the complete scene
silhouette, counting overlapping projections once. Use
`--blockage-scope scene` when the specified blockage limit applies to the
whole scene. The default limit scope is the target building.

`./scripts/check-surrounded-case runs/context-check` runs the reference
surrounded case with the pinned OpenFOAM launcher and the geometry extra.
It checks both pressure integrations, structural load transfer, and separate
target and scene blockage. It then replays the archived case and verifies
that it reproduces the same report. CI runs the same script.

New imported runs record `stl-solve-inputs.json` before OpenFOAM starts. It binds the report to the mesh files, source surface, case inputs, boundary fields, and solver dictionaries. Regeneration rejects changed files. Summaries of older runs mark the missing execution snapshot explicitly.

Request absolute-thickness prism layers on the imported building wall with:

```bash
windforma mesh-stl examples/box.toml examples/geometry/trapezoid.stl --case runs/prism \
  --wall-layers 3 --first-layer-m 0.75 --layer-expansion 1.25 \
  --foam-launcher ./scripts/openfoam-docker
```

The requested first thickness is in metres. OpenFOAM can omit layers where local geometry or quality limits prevent extrusion. Windforma raises an error when no layer cells are retained. Compare layer coverage and wall y+ after solving. The controls leave the ground patch on its existing rough-wall treatment.

`report-stl-mesh` includes `wall_layer_coverage` when layers were requested. It reconciles the final retained cell count with `checkMesh` and records the face coverage OpenFOAM reported in its last extrusion iteration. Face coverage counts faces. Assess wall treatment using y+ and the physical distribution of area as well.

```bash
windforma compare-stl runs/cad-mesh runs/prism --require-converged
```

Use `windforma compare-stl-mesh runs/cad-mesh runs/prism` before running the
solver to compare cell count, wall face count, mesh quality, excluded volume
error, and retained layers. The command requires the same normalized STL,
wind, building dimensions, and domain settings in both cases.

After OpenFOAM passes `checkMesh`, Windforma writes checksums for the fluid
mesh, source surface, mesh input files, and validation logs. `report-stl-mesh`
and `run-stl` verify this record before using the mesh. `copy-stl-mesh`
preserves the record when it copies the mesh for a new solver experiment.

For an imported grid sensitivity study, mesh and solve the same STL at three
distinct `solver.cells_per_height` values. Keep the other case and meshing
settings fixed. Pass the three solved cases to `windforma stl-grid-study`
in any order. The report uses measured equivalent cell sizes, shows the
change in wall face count and excluded volume, and estimates Richardson
extrapolation and fine-grid GCI for quantities with a positive monotonic fit.
The estimate describes the tested grid family and its steady numerical loads.

Check how local pressure changes with resolution using the same three cases
and tap coordinates:

```bash
windforma stl-pressure-grid-study runs/coarse runs/medium runs/fine \
  --taps examples/geometry/trapezoid-taps.csv --max-distance-m 0.2
```

Each row shows the Cp series and wall mapping across the grids. A positive
monotonic fit yields a local GCI estimate. A change in the mapped face can
contribute to the variation observed at a tap.

Prepare a directional study around the same normalized building with
`windforma prepare-stl-directions examples/box.toml examples/geometry/trapezoid.stl --study runs/cad-directions --angles 90 270`.
Each case has its own background domain and inlet and outlet patches. Surface
refinement, wake refinement, and wall layer options match `mesh-stl`. The
study manifest records the common normalized geometry checksum and the angles.

Mesh and solve all of the study directions with
`windforma run-stl-directions runs/cad-directions --require-converged`.
The command checks the source geometry and shared case settings before running
OpenFOAM. Repeating it regenerates reports for completed cases and continues
with untouched cases or cases with a validated fluid mesh. Inspect a case's
logs when meshing or solving stops partway through that case.

Use `windforma status-stl-directions runs/cad-directions` to inspect an
existing study without running OpenFOAM. It shows the available artifacts,
last logged solver iteration, and reported screening result for each angle.
With `--require-converged`, the command returns status 2 until every angle has
a valid report that passes the numerical checks.

Generate a report with
`windforma stl-direction-envelope runs/cad-directions --require-converged`.
The report lists the minimum and maximum of each signed force and moment
component, its governing sampled wind direction, and the screening status
of every case. The reported limits cover the angles listed in the study.

Use the same tap coordinates across the solved directions with
`windforma stl-pressure-envelope runs/cad-directions examples/geometry/trapezoid-taps.csv --max-distance-m 0.2 --require-converged`.
The minimum and maximum Cp for each tap include the corresponding wind
direction. Each contributing sample retains its wall mapping and distance.

`windforma stl-flow-envelope runs/cad-directions examples/geometry/trapezoid-flow-points.csv`
samples the same volume points in each solved direction. It reports the
minimum and maximum mean speed, speed ratio, and along-wind velocity at
every point, together with the contributing OpenFOAM records. The command
also supports `--require-converged` and `--maximum-angle-gap-deg`.

Combine the resulting local speed ratios with a reference wind climate
using CSV columns `wind_from_deg,reference_speed_m_s,hours`. Each row counts
the hours represented by that direction and reference speed. A zero-speed
row may leave the direction empty. Use the same reference height as the CFD
study and use a solved direction for each positive-speed row.

```bash
windforma stl-wind-climate flow-envelope.json climate.csv \
  --reference-height-m 40 --speed-thresholds 2 4 8 --require-converged
```

The report scales the steady mean-speed ratios per bin and gives the weighted
mean speed, maximum bin mean speed, and hours strictly above each threshold.

To use a climate direction between solved angles, set
`--maximum-interpolation-gap-deg` to a project limit. The report records the
two enclosing directions and their weights for linear interpolation of the
mean-speed ratio. The same rule applies to intervals that cross north.

Apply project-specific speed limits at the named probes with
`windforma qualify-stl-wind-climate climate-report.json criteria.toml`.
Each criterion tests the percentage of recorded hours strictly above a
computed speed threshold.

```toml
[[limits]]
id = "west"
threshold_m_s = 4.0
max_exceedance_percent = 30.0
```

The command returns status 2 for an exceeded limit or a point and threshold
missing from the climate report.

Load and pressure envelopes for both geometry types report the gaps between
sampled angles, including the interval that crosses north. Use
`--maximum-angle-gap-deg` to require a project's sampling interval. The
envelope keeps the simulated results and returns status 2 when a gap exceeds
the limit.

The comparison requires identical normalized geometry, wind, and domain. It reports changes in force, overturning moment, building mean y+, and mesh cells alongside layer coverage and both numerical screening statuses.

New imported solves export the wall's per-face y+ along with pressure. Measure the area within a range selected for the project's wall model:

```bash
windforma audit-stl-yplus runs/prism --minimum-y-plus 30 --maximum-y-plus 300
```

The report gives the area-weighted mean and percentages below, within, and above the supplied range. For a previously solved case whose VTK lacks y+, export the final `building` patch with `foamToVTK -latestTime -ascii -no-internal -no-point-data -patches '(building)' -fields '(yPlus)' -name YPLUS-VTK`, then pass that `building.vtp` with `--surface`.

### Reproduce the sampled story envelopes

The reference study uses the same 40 m tower and neighboring STL for all three incoming bearings. The calculations use the bundled four-node schedule, a 20 m/s reference speed at 40 m and 400 steady iterations per direction. From the repository root, run the following commands with the pinned OpenFOAM launcher.

```bash
tower=src/windforma/workspace_assets/examples/tower
study=runs/tower-winds
windforma prepare-stl-directions examples/box.toml "$tower/constant/triSurface/building.stl" \
  --context-stl "$tower/constant/triSurface/context.stl" --study "$study" --angles 45 135 270
windforma run-stl-directions "$study" --foam-launcher ./scripts/openfoam-docker
windforma export-stl-story-loads "$study" "$tower/trapezoid-stories.csv" \
  --output "$study/story-loads.csv" > "$study/envelopes.json"
```

For each story, `story_envelopes[].components` pairs the signed SI minimum and maximum with their load case IDs and sampled bearings. `angular_coverage` includes the wraparound gap. `load_cases` records numerical screening and the source summary fingerprint for each direction. The greatest gap in this three-direction example is 135°. Apply each direction's full set of concurrent nodal loads as one structural load case. Use `--require-converged` on export when every contributing run must pass numerical screening.

In the bundled run, all three directions passed numerical screening and independently matched the OpenSees support and joint actions. At the roof node, the signed vertical-axis couple ranged from −120.723 kN·m at 135° to +187.815 kN·m at 45°.

The source pressure includes the target wall and roof. Couples use the attachment node as their reference. To independently check a selected direction with OpenSees, pass its numbered case folder and load case ID to the structural verifier.

```bash
windforma verify-story-import "$study/case-002" "$study/story-loads.csv" \
  "$tower/trapezoid-stories.csv" --load-case case-002
```

[Bundled CSV and reproducible load cases](../src/windforma/workspace_assets/examples/tower) · [OpenSees import](structural-import.md)

## Qualify an imported case

`qualify-stl-study STUDY CRITERIA` applies one criteria file to each wind
direction. The report includes the measured checks and status per case,
including missing solver evidence for unfinished cases. It returns status
2 if any direction lacks the requested evidence or exceeds a limit.

```bash
windforma qualify-stl runs/prism project-criteria.toml
```

Set the limits from the project validation plan. For example, the following illustrates the file format.

```toml
[mesh]
max_volume_error_percent = 0.25
```

Optional mesh criteria are `max_volume_error_percent`, `max_aspect_ratio`, `max_non_orthogonality_deg`, and `minimum_layer_face_percent`. Add `[solve]` with `require_screening_passed = true` to check the solved case status. The optional `[wall_y_plus]` table uses `minimum`, `maximum`, and `minimum_area_percent`. The command reports each actual value and limit, returns status 2 if a criterion fails, and can run mesh-only criteria before solving. The reported layer face fraction uses face counts. The y+ coverage uses wall area.

Refine the core mesh next to the imported surface independently of the wall layers:

```bash
windforma mesh-stl examples/box.toml examples/geometry/trapezoid.stl --case runs/wall-refined \
  --wall-refine-distance-m 7 --wall-refine-level 3 --foam-launcher ./scripts/openfoam-docker
```

The distance is measured from the STL. Distance and wake refinement can be combined. After remeshing, inspect wall-layer coverage, mesh quality and y+ to assess whether the change improved the local result.

## Measured mean flow near a building

`benchmark-stl-flow` compares a `sample-stl-flow` report with observed mean velocity components. Use a CSV with `id,x_m,y_m,z_m,u_m_s,v_m_s,w_m_s` and express both the coordinates and velocities in the case axes. Every ID and location must match a simulated probe. Cite the source and classify it as `wind_tunnel`, `field`, or `synthetic`.

Include a `k_m2_s2` column when the observations also provide turbulent kinetic energy. The report pairs each measured value with the solved RANS field `k`, records errors in m²/s², and reports RMSE relative to the square of the reference mean speed.

```bash
windforma benchmark-stl-flow runs/model flow-probes.json observations.csv \
  --source 'Dataset citation and persistent identifier' --dataset-kind wind_tunnel
```

The result records signed bias, mean absolute error, and root mean square error for each axis alongside the probe and observation fingerprints. It reports the numerical screening outcome separately. Set evaluation limits and compare inlet, geometry, and experimental conditions for the intended application.

### AIJ Case A model-scale replay

Use the measured velocity field around the AIJ 1:1:2 prism. `RS-caseA.csv` contains 186 measurements. Ishihara et al. provide the original data under CC BY 4.0. The script renames the coordinate and mean velocity columns and preserves their values and axes. [AIJ Case A dataset](https://doi.org/10.5281/zenodo.15050147) · [Data licence](https://creativecommons.org/licenses/by/4.0/)

```bash
curl -fL -o RS-caseA.csv 'https://raw.githubusercontent.com/Eddy3D-Dev/AIJ-Data-Validation/c5f33b5bdb7da5000f20af3c481603b5149224b5/raw/cases/case-a/RS-caseA.csv'
./scripts/check-aij-case-a RS-caseA.csv runs/aij-case-a
```

The prism is 0.08 × 0.08 × 0.16 m. Tunnel direction 0° blows toward +X and corresponds to Windforma direction 270°. The model uses 4.491 m/s at roof height, a 0.668 mm approach roughness length and an effective kinematic viscosity of 2.994 × 10⁻⁵ m²/s to match the reported Reynolds number of 24,000. This first solve uses open-domain boundaries and a neutral log-law inlet. Matching the experimental tunnel boundaries and measured turbulence profiles remains future calibration. [Geometry, coordinate frame and measured approach flow](https://github.com/Eddy3D-Dev/AIJ-Data-Validation/blob/c5f33b5bdb7da5000f20af3c481603b5149224b5/docs/cases/case-a/data.md)

OpenFOAM v2512 at 600 iterations on 57,917 cells passed the numerical checks. Reference-speed-normalized RMSE was 23.9% along X, 5.2% along Y and 5.4% along Z. Mean streamwise bias was −0.66 m/s. The y+ audit measured 99.1% of the wall area in the illustrative range 30–300. The mean-velocity comparison applies to this configuration and resolution. Pressure and peak loads require separate validation.

At those 186 locations, the modeled turbulent kinetic energy had a signed bias of −0.566 m²/s² and RMSE of 0.896 m²/s². This comparison uses the wind-tunnel workbook's `k` column. It quantifies the turbulence mismatch for the same initial configuration and grid.

Compare the analytic inlet directly with the approach-flow measurements using `windforma benchmark-inlet runs/aij-case-a/inputs.toml approach.csv --source 'AIJ UWE Case A (112)' --dataset-kind wind_tunnel`. Convert the published `AF_caseA.csv` columns `z(m)`, `U(m/s)`, and `k(m2/s2)` to `height_m`, `mean_speed_m_s`, and `k_m2_s2`, respectively. The comparison covers the prescribed profile at those heights. The solver's exported inlet faces are checked separately by `audit-inlet`. [Pinned approach-flow data](https://github.com/Eddy3D-Dev/AIJ-Data-Validation/blob/c5f33b5bdb7da5000f20af3c481603b5149224b5/raw/cases/case-a/AF_caseA.csv)

Across all 24 measured heights, the prescribed mean speed had RMSE 0.586 m/s and the modeled inlet k had RMSE 0.210 m²/s². Mean speed matches the specified 4.491 m/s at roof height by construction. At 5 mm, the prescribed and measured mean speeds are 1.751 and 2.745 m/s, respectively.

`windforma fit-inlet-roughness runs/aij-case-a/inputs.toml approach.csv --roughness-bounds-m 0.000001 0.02 --fit-heights-m 0.02 0.3` adjusts one parameter while holding the reference height and speed fixed. With the 16 points from 0.02 to 0.30 m, the fit changed roughness from 0.668 to 0.626 mm. Speed RMSE within that height range changed from 0.17817 to 0.17805 m/s. The eight remaining points worsened from 0.983 to 0.986 m/s. The JSON records both groups and leaves the case inputs untouched.

To prescribe a measured velocity profile, add `inlet_velocity_profile = [[0.005, 2.745], [0.04, 3.435], [0.16, 4.491]]` to `[wind]`, using the heights in metres and speeds in m/s from the experiment. The example illustrates the input format. Supply at least two distinct heights in increasing order. OpenFOAM interpolates linearly and extends each end at its nearest speed. Windforma scales the speeds to match `reference_speed_m_s` at `reference_height_m`, so keep both reference quantities consistent with the experiment and check the reported scale. Use `audit-inlet-flux` to compare native inlet velocity against the specified profile and its continuous area integral.

Use `inlet_tke_profile = [[0.005, 0.372], [0.04, 0.492], [0.10, 0.585]]` to prescribe turbulent kinetic energy independently. Supply positive values in m²/s² and heights in metres. These values use the same height interpolation and endpoint extension and keep their original magnitude. Dissipation ε and wall roughness continue to use the roughness-based models. `audit-inlet` checks both turbulence fields as well as velocity against the chosen boundary profiles.

Repeat the Case A workflow with the 24 measured approach-flow heights by supplying the pinned approach-flow CSV.

```bash
curl -fL -o AF_caseA.csv 'https://raw.githubusercontent.com/Eddy3D-Dev/AIJ-Data-Validation/c5f33b5bdb7da5000f20af3c481603b5149224b5/raw/cases/case-a/AF_caseA.csv'
./scripts/check-aij-case-a RS-caseA.csv runs/aij-case-a-tabulated AF_caseA.csv
```

On the same 57,917-cell mesh and 186 measurement points, the measured-profile replay reduced streamwise speed RMSE from 1.073 to 1.016 m/s. Cross-stream and vertical RMSEs were 0.214 and 0.242 m/s. Turbulent kinetic energy RMSE changed from 0.896 to 0.885 m²/s². All target wall area was within the illustrative y+ range 30–300. Over the 780 exported inlet faces, the absolute prescribed versus native volume flux difference was 0.0000074%. The comparison measures the combined effect of prescribing measured speed and k. The native run uses open-domain boundaries and modeled dissipation. The prescribed speed and k reproduce the approach-flow points used as inputs, while the 186 measurements around the prism provide the downstream check.

### Grid sensitivity for the measured mean-flow comparison

Make two additional runs from the Case A prism and inputs with `cells_per_height = 8` and `14`, changing only that setting. Use `mesh-stl` and `run-stl` for each directory. Sample all three runs with `sample-stl-flow` and the same `observations.csv`. Supply each case with its own probe report.

```bash
windforma benchmark-stl-flow-grid runs/aij-case-a/observations.csv \
  --run runs/aij-grid-8 runs/aij-grid-8-probes.json \
  --run runs/aij-case-a/case runs/aij-case-a/probes.json \
  --run runs/aij-grid-14 runs/aij-grid-14-probes.json \
  --source 'AIJ UWE Case A (112), https://doi.org/10.5281/zenodo.15050147' \
  --dataset-kind wind_tunnel
```

The 28,794, 57,917 and 151,954-cell simulations gave streamwise RMSE of 1.022, 1.073 and 0.987 m/s. Streamwise velocities changed non-monotonically at 95 of 186 probes. Streamwise force also changed non-monotonically across these grids. Review the uncertainty status of each quantity before applying any extrapolation. The report keeps the grid sensitivity of each simulated velocity component separate from the observed error on each grid.

## Fixed-step transient model-time loads

```bash
windforma run-transient examples/transient-box.toml --case runs/transient-box \
  --time-step-s 0.004 --steps 160 --foam-launcher ./scripts/openfoam-docker
```

This model starts from uniform interior fields, applies the configured inlet and wall conditions, and advances the incompressible k–ε URANS equations with OpenFOAM `pimpleFoam` and first-order Euler time integration. The two correctors in each of two outer loops apply to every physical time step. OpenFOAM writes total, pressure, and viscous loads at every step and exports the wall pressure at the final time. `transient-summary.json` records expected and observed samples, checked mesh information, the solver build, and checksums of the exact inputs and raw load files. The 0.64 s example exercises start-up and file generation. Engineering peak use requires a justified sampling interval and analysis duration, flow development, time-step and grid sensitivity, and comparison with suitable measurements.

Select a model-time window explicitly to inspect resolved total loads. JSON records the actual sampled range, signed extrema, mean, standard deviation and the simultaneous force and moment vectors at each extremum. Sampled extremes are discrete values from the simulated interval. The command verifies the raw native files against their execution checksums.

```bash
windforma transient-load-window runs/transient-box --start-s 0.32 --end-s 0.64 > modeled-load-window.json
```

In the workspace, open the completed case, choose **Loads by time window**, and enter the start and end in model seconds. The table shows the actual first and last samples and the timestamps of the signed extrema. **Load-window summary JSON** downloads the same report as the CLI, including the simultaneous load vectors and native source fingerprints.

Use **Load history CSV** or `windforma export-transient-series runs/transient-box --start-s 0.32 --end-s 0.64` for one row per recorded time. Columns contain model seconds, total force XYZ in newtons, and base moment XYZ in newton-metres. Save the JSON with the CSV to carry the model-time window and source fingerprints into independent review.

`windforma audit-transient-courant runs/transient-box --maximum-courant 0.25` checks that the solver logged exactly one pre-step Courant observation for each planned physical step. Each observation is paired with the end time of the step it precedes. Supply a project-specific maximum to flag steps exceeding that threshold. The example threshold is a diagnostic setting for the demonstration case.

```bash
windforma run-transient examples/transient-box.toml --case runs/transient-box-fine \
  --time-step-s 0.002 --steps 320 --foam-launcher ./scripts/openfoam-docker
windforma compare-transient-steps runs/transient-box runs/transient-box-fine \
  --start-s 0.32 --end-s 0.64 > transient-step-sensitivity.json
```

The comparison checks the same model inputs, final model time, native mesh, solver build, and first and last included sample times. With v2512 and 2,076 cells, halving the time step from 0.004 to 0.002 s lowered the maximum observed Courant number from 0.1427 to 0.0718. Over 0.32–0.64 s, the refined case raised mean streamwise force by 0.0613 N and the sampled maximum by 0.0312 N. This two-step comparison covers start-up on one grid. A flow-developed study and more refinement levels are needed for time-step and mesh independence conclusions.

Run `./scripts/check-transient-steps runs/transient-check` to reproduce both executions, their Courant audits and the comparison in a new directory. The OpenFOAM integration workflow runs the same script and retains the input plans, reports, wall y+ summaries, and native force, moment, and solver logs.

Use a checked STL mesh to run the same physical-time workflow on imported geometry. If a steady solve already uses that mesh, copy it into a new case to retain the original results.

```bash
windforma copy-stl-mesh runs/aij-case-a-tabulated/case --case runs/aij-transient
windforma run-stl-transient runs/aij-transient --time-step-s 0.0002 --steps 40 \
  --foam-launcher ./scripts/openfoam-docker
windforma transient-load-window runs/aij-transient --start-s 0.004 --end-s 0.008
```

This short experiment checks time marching and modeled load transfer on the Case A prism mesh. OpenFOAM v2512 completed 40 steps on 57,917 cells. Maximum Courant number was 0.383 and the 0.004–0.008 s window contained 21 samples. The transient summary verifies the original imported geometry, checked mesh, and generated solver inputs. It records per-patch y+ with the final model time and raw-file checksum. The workspace identifies the imported geometry and displays the same model-time results and exports.

## Compare measured pressure-force variation and peaks

`benchmark-transient-force` compares along-wind pressure-force coefficients from a completed rectangular case and an independent reference. The coefficient is the pressure-only force projected onto the downwind vector, divided by reference dynamic pressure and the projected frontal area. The command verifies recorded CFD inputs, mesh and load files and checks the reference CSV against its metadata checksum. Both histories are compared at the reference cadence on equal-duration non-overlapping blocks. If the native solver steps divide the reference interval exactly, the command selects the native sample at each reference interval. This point sampling applies no antialiasing filter. Each block includes its end sample and excludes its start sample. Each record has its own start time, so peaks in independent laboratory and CFD records need no phase alignment.

The JSON records each block's mean, population standard deviation and signed extrema, plus the median and range of each statistic across blocks. Block minima and maxima are observed sample extrema at the chosen duration and cadence. Design return periods, structural response, scale effects, and the statistical uncertainty of peak estimates require additional evidence.

### University of Florida rectangular prism

The UF NHERI record contains 20,000 pressure samples at 625 Hz across 509 taps. The model is 0.30 m along wind, 0.60 m across wind and 0.50 m tall, with a 12.2562 m/s roof reference speed. The reference reducer uses the 130 taps on each of the two opposing walls normal to the wind. Each tap represents the area bounded by midpoints to neighbouring taps and the wall edges. The windward area-mean Cp minus the leeward area-mean Cp gives the along-wind pressure-force coefficient. The Windforma model assigns west to the measured windward face and uses a bearing of 270°. [WE-UQ experiment and Duarte et al. (2023) citation](https://github.com/NHERI-SimCenter/WE-UQ/blob/2e6a617135111e618f0622ae3ee051e0c93e7d8b/Examples/weuq-0016/README.rst)

```bash
curl -fL https://raw.githubusercontent.com/NHERI-SimCenter/WE-UQ/2e6a617135111e618f0622ae3ee051e0c93e7d8b/Examples/weuq-0016/src/CpSimCenter.mat -o CpSimCenter.mat
python -m pip install 'numpy>=1.26' 'scipy>=1.12'
python scripts/prepare-uf-prism-reference.py CpSimCenter.mat runs/uf-prism-reference
windforma run-transient examples/benchmarks/uf-prism-transient.toml --case runs/uf-prism \
  --time-step-s 0.0016 --steps 3000 --foam-launcher ./scripts/openfoam-docker
windforma benchmark-transient-force runs/uf-prism runs/uf-prism-reference/along-wind-force.csv \
  runs/uf-prism-reference/reference.json --model-start-s 0.96 --reference-start-s 0 \
  --block-duration-s 0.64 --blocks 6 > runs/uf-prism-benchmark.json
windforma audit-transient-courant runs/uf-prism > runs/uf-prism-courant.json
```

The pilot uses 3,000 steps at 0.0016 s, excludes the first 0.96 s of the simulation, and compares six 0.64 s blocks of 400 samples. The model uses a smooth logarithmic inlet with assumed 0.0005 m roughness because the archived tap series does not provide the synchronized inflow turbulence. The reference window covers the first 3.84 s of the measured 32 s record.

The sensitivity runs use 9 instead of 6 cells per building height or halve the time step on the original checked mesh. They retain the same executed model duration, 4.8 s. The half-step run contributes every second sample at the measured 625 Hz cadence.

```bash
sed 's/^cells_per_height = 6$/cells_per_height = 9/' examples/benchmarks/uf-prism-transient.toml > runs/uf-prism-fine.toml
windforma run-transient runs/uf-prism-fine.toml --case runs/uf-prism-fine \
  --time-step-s 0.0016 --steps 3000 --foam-launcher ./scripts/openfoam-docker
windforma run-transient examples/benchmarks/uf-prism-transient.toml --case runs/uf-prism-half-step \
  --time-step-s 0.0008 --steps 6000 --foam-launcher ./scripts/openfoam-docker
for case in uf-prism-fine uf-prism-half-step; do
  windforma benchmark-transient-force "runs/$case" runs/uf-prism-reference/along-wind-force.csv \
    runs/uf-prism-reference/reference.json --model-start-s 0.96 --reference-start-s 0 \
    --block-duration-s 0.64 --blocks 6 > "runs/$case-benchmark.json"
  windforma audit-transient-courant "runs/$case" > "runs/$case-courant.json"
done
```

The following values are medians across the first six blocks of each record. All CFD cases ran with OpenFOAM v2512 and two MPI ranks.

| Record | Solver time step | Block mean | Block standard deviation | Block minimum | Block maximum | Maximum Courant number |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| UF wind tunnel | — | 1.078 | 0.295 | 0.514 | 1.685 | — |
| CFD, 5,304 cells | 0.0016 s | 1.061 | 3.64 × 10⁻⁷ | 1.061 | 1.061 | 0.481 |
| CFD, 14,730 cells | 0.0016 s | 1.108 | 6.63 × 10⁻⁷ | 1.108 | 1.108 | 0.665 |
| CFD, 5,304 cells, half time step | 0.0008 s | 1.073 | 2.97 × 10⁻⁷ | 1.073 | 1.073 | 0.243 |

![Medians and ranges for six force blocks show similar means and much smaller CFD maxima than the wind tunnel](images/uf-prism-peak-comparison.png)

The CFD means are within 3% of the initial measured window. The median block maximum is 34–37% lower than measured across the three CFD runs, and the resolved fluctuations are small. Using each of eight disjoint 3.84 s windows of the test record in turn, the original CFD case underestimates the median block maximum by 22–44%. Grid refinement and halving the time step leave the peak deficit substantial. This smooth-inlet URANS setup fails to reproduce the measured pressure-force variation and does not qualify design peak loads. The sensitivities apply to the checked meshes and the evaluated model-time windows.

### Evaluate a fluctuating inlet with LES

For rectangular transient cases with one planar inlet, `--dfsem` selects OpenFOAM's divergence-free synthetic eddy method with Smagorinsky LES. Wind must come from a cardinal direction. The solver uses a cube-root-volume filter width, second-order backward time integration and LUST velocity convection. The same Job mean wind profile and rough-ground setting supply the case boundary conditions. A mapped table linearly interpolates the DFSEM profile and holds the statistics constant beyond its lowest and highest heights.

The profile TOML identifies `source` and `source_kind` (`measured` or `assumed`), OpenFOAM's `delta_m` characteristic flow length, and the optional `minimum_cells_per_eddy` (default 5). Each `[[profile]]` row gives height `height_m`, integral length `integral_length_m`, and six `reynolds_stress_m2_s2` components in the order `uu, uv, uw, vv, vw, ww`. The axes are downwind, horizontal left of the direction of flow, and up. Windforma checks positive-definite tensors before writing the case and records fingerprints of the source profile and all mapped OpenFOAM fields.

The following experiment keeps the dimensions, mean inlet and reference speed of the UF prism. The pressure dataset provides no matching inflow statistics. The [assumed profile](../examples/benchmarks/uf-prism-dfsem-assumed.toml) uses component standard deviations of 2.5, 1.9 and 1.25 times the Job friction velocity, streamwise–vertical Reynolds stress of minus that velocity squared, and integral lengths increasing from 0.10 to 0.30 m. It sets one minimum cell per eddy for the coarse pilot mesh. These are sensitivity inputs, with no calibration against the target force series.

```bash
windforma run-transient examples/benchmarks/uf-prism-transient.toml --case runs/uf-prism-les \
  --time-step-s 0.0016 --steps 3000 --dfsem examples/benchmarks/uf-prism-dfsem-assumed.toml \
  --foam-launcher ./scripts/openfoam-docker
windforma benchmark-transient-force runs/uf-prism-les runs/uf-prism-reference/along-wind-force.csv \
  runs/uf-prism-reference/reference.json --model-start-s 0.96 --reference-start-s 0 \
  --block-duration-s 0.64 --blocks 6 > runs/uf-prism-les-benchmark.json
windforma audit-transient-courant runs/uf-prism-les > runs/uf-prism-les-courant.json
```

Run the same command with `runs/uf-prism-fine.toml` from the mesh sensitivity above and a fresh case path to repeat the 14,730-cell experiment. LES and URANS differ in their turbulence, inlet and discretization settings, so the comparison measures the change between these two configurations.

| Record | Median block mean | Median block standard deviation | Median block maximum | Maximum Courant number |
| --- | ---: | ---: | ---: | ---: |
| UF wind tunnel | 1.078 | 0.295 | 1.685 | — |
| Smagorinsky LES with DFSEM, 5,304 cells | 0.931 | 0.109 | 1.312 | 0.539 |
| Smagorinsky LES with DFSEM, 14,730 cells | 1.082 | 0.072 | 1.316 | 0.727 |

Both OpenFOAM v2512 runs completed 3,000 steps on two MPI ranks. The LES configurations resolved a fluctuating load and reduced the median block maximum deficit to approximately 22%. The finer mesh was close to the measured mean and reproduced about a quarter of the measured block standard deviation. These two runs support an inlet sensitivity result. Design-peak qualification requires matched inflow turbulence, broader mesh and time-step studies, more independent records, and a design-duration peak estimate.

### Diagnose fluctuation bands and peak duration

Run the force benchmark with spectral segments and additional peak durations. Use the same compared model and reference intervals as in the LES experiment. `--save-diagnostics` writes the JSON to the case for the browser workspace. Omit the flag to write the JSON to standard output.

```bash
windforma benchmark-transient-force runs/uf-prism-les-fine runs/uf-prism-reference/along-wind-force.csv \
  runs/uf-prism-reference/reference.json --model-start-s 0.96 --reference-start-s 0 \
  --block-duration-s 0.64 --blocks 6 --spectrum-segment-samples 512 \
  --band-edges-hz 0 4 12 40 312.5 --duration-sweep-s 0.16 0.32 0.64 1.28 --save-diagnostics
```

The one-sided Welch estimate removes each segment mean and applies a periodic Hann taper with half the segment length rounded down as overlap. The FFT pads other segment lengths to the next power of two. The report distinguishes nominal resolution from the displayed bin spacing. Band power sums frequency bins whose centres lie in the half-open interval, with the Nyquist bin included when the band ends there. Both records are analysed at the common cadence. Selecting alternate native samples to reach that cadence applies no antialiasing. Unused tail samples are reported for spectra and peak blocks.

For the 14,730-cell case and the initial measured window, the spectrum used eight 512-sample segments at 625 Hz, with 1.22 Hz nominal resolution. Integrated power is in squared pressure-force coefficient.

| Frequency band (model Hz) | OpenFOAM power | Measured power | OpenFOAM as a share of measured |
| --- | ---: | ---: | ---: |
| 0–4 | 0.002004 | 0.062541 | 3.2% |
| 4–12 | 0.000532 | 0.018946 | 2.8% |
| 12–40 | 0.000075 | 0.002768 | 2.7% |
| 40–312.5 | 0.002474 | 0.001055 | 234% |

The first three bands contain most of the observed force fluctuation power. The fine LES case retains about 6% of the total observed power across all bins. Both spectra reach their highest positive-frequency bin at 1.22 Hz, the first nonzero frequency bin at this resolution. Longer records are needed to distinguish nearby frequencies at that scale.

Across 0.16, 0.32, 0.64 and 1.28 s blocks, the median maxima were 1.238, 1.272, 1.316 and 1.324 in the model and 1.495, 1.621, 1.685 and 1.741 in the reference. The relative shortfall increased from 17.2% to 24.0%. These are comparisons of recorded sample extrema over one selected window. A design-duration peak or return level requires longer and independent records.

### Compare an external CFD history

Use the verified rectangular-case mesh to start a comparison in Ansys Fluent. The export checks the case fingerprints, writes an ASCII Fluent `.msh`, and imports it back into OpenFOAM. Checks compare cell count, bounding box, fluid volume, and the face counts of all named boundary zones.

```bash
python scripts/export-fluent-benchmark.py runs/uf-prism runs/uf-prism-fluent \
  --foam-launcher ./scripts/openfoam-docker
```

Open `building.msh` in Fluent in metre units and verify the boundary conditions before solving. The OpenFOAM exporter assigns the generic `inlet` and `outlet` zones the Fluent pressure-outlet type. Set `inlet` to a velocity inlet and apply the archived mean velocity profile and the agreed turbulence treatment. The `windforma-inputs.json` and `mesh-transfer.json` files carry the physical conditions, solver time step, boundary inventory and source mesh fingerprints. The round trip checks mesh transfer in OpenFOAM. The Fluent run and output require an external solver.

The 5,304-cell UF prism export retained 10 named boundary zones. The OpenFOAM round trip passed `checkMesh`, matched the source domain bounds and fluid volume, and retained the face count for each zone.

Export the pressure contribution to along-wind force from the other solver at the common fixed cadence. Normalize by the same reference dynamic pressure and projected area. The CSV columns are `model_time_s,along_wind_pressure_force_coefficient`. Start the timeline at the first positive time step and supply one consecutive sample per row. Use the JSON produced by the UF reducer as a schema example, with `source_kind` set to `commercial_cfd`, the actual solver name and version in `source`, and a fresh `series_sha256`. Supply the actual model dimensions, wind-from bearing, roof reference speed and reference height under `conditions`. The CLI checks those values against the Windforma case.

Record geometry, domain, inflow and turbulence model, mesh, solver settings, force surface selection, and run hardware with both cases. Preserve the raw solver exports for review. The comparison verifies the declared load and time basis and can expose disagreement in reported peaks. Like-for-like solver validation additionally depends on the experimental and numerical conditions in those source records.
