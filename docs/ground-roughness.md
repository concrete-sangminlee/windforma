# How a change in ground roughness affects the wind profile

Use this experiment to check what happens when a neutral atmospheric boundary layer crosses a sharp change in aerodynamic roughness length (z₀). The example sends a west wind across level ground. The inlet uses z₀ = 0.10 m throughout. At case x = 0 the ground changes from 0.10 m to 0.45 m. The projected coordinates are illustrative, and the land cover is synthetic.

## Run the mapped case

From a Windforma checkout with the package installed and Docker running, use a fresh case directory.

```sh
windforma run-abl examples/box.toml --case runs/rough-step \
  --ground-map examples/ground-roughness-step.json \
  --foam-launcher ./scripts/openfoam-docker --require-converged
windforma sample-abl runs/rough-step --fractions 0.1 0.4 0.75 \
  --heights 5 10 20 40 80 --foam-launcher ./scripts/openfoam-docker > runs/rough-step/probes.json
windforma audit-abl runs/rough-step runs/rough-step/probes.json
windforma workspace --root runs
```

Open **rough-step → Ground roughness**. Read the source, version and projected coordinate system beside the north-up coverage grid. The grid displays the maximum assigned z₀ in each displayed block. Hatching marks blocks without sampled faces. Under **Case files**, download **Ground face mapping** to inspect each wall face or **Source roughness raster** to recover the exact input.

## Supply a raster

Start from the [example JSON](../examples/ground-roughness-step.json). The file represents aerodynamic roughness lengths in metres. Convert land-cover classes to reviewed z₀ values before importing them. Record the data vintage and the conversion method in the source and version fields.

| JSON field | Meaning |
| --- | --- |
| `schema_version`, `source`, `version` | Use schema 1 and identify the dataset and revision. |
| `crs` | Projected coordinates in metres. Supported identifiers cover WGS 84 UTM zones in both hemispheres, EPSG:5179, EPSG:5181 and EPSG:5186. |
| `case_origin_en_m` | Easting and northing of case (0, 0) in that CRS. |
| `case_to_grid_deg` | Counterclockwise rotation from projected east to case +x. At +90°, case +x points north and +y points west. |
| `southwest_en_m` | Outer southwest corner of raster cell (row 0, column 0). |
| `cell_size_m` | Side length of a square, grid-aligned cell in the projected CRS. |
| `z0_m_south_to_north` | Rows run south to north, columns west to east. Each entry is a positive finite length in metres or `null` for a masked cell. |

Windforma reads native ground patch face centres from OpenFOAM after meshing. Each centre gets the value from the cell containing it. West and south edges are inclusive. A centre on the outer east or north edge falls outside the raster. A centre outside coverage or in a masked cell stops the run before solving. Each input may contain up to one million raster cells and occupy up to 16 MiB.

The mapped boundary applies to the ground wall of a steady, flat, empty domain. The reference building dimensions set domain and mesh scales. There are no explicit buildings in this experiment. Applying mapped roughness to terrain with resolved buildings would require a separate footprint treatment to avoid counting their roughness twice. Source, mapping CSV and native boundary values each carry a SHA-256 fingerprint in the solved summary. Sampling and comparison verify these identities.

## Reproduce the numerical check

```sh
windforma run-abl examples/box.toml --case runs/scalar \
  --foam-launcher ./scripts/openfoam-docker --require-converged
windforma sample-abl runs/scalar --fractions 0.1 0.4 0.75 --heights 5 10 20 40 80 \
  --foam-launcher ./scripts/openfoam-docker > runs/scalar/probes.json
python scripts/check-ground-roughness.py runs/scalar runs/terrain-study --foam-launcher ./scripts/openfoam-docker
```

The check solves two additional cases on the same mesh and writes `runs/terrain-study/comparison.json`. First it compares a uniform 0.10 m raster with the scalar boundary at every probe. The absolute tolerance is 10⁻⁶ in the native units for each velocity component, turbulent kinetic energy k and dissipation ε. It then compares the spatial step against the uniform raster. All three runs must pass the solver residual check, and the along-wind speed at the 75% station, 5 m above ground, must decrease by more than 0.1 m/s. The comparison reports signed changes at every station and height. These criteria test the numerical implementation on this mesh. Site accuracy requires independent measurements.
