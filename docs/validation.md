# CFD validation

Use the example case to verify case generation, the OpenFOAM run, and extraction of surface pressures, forces, and moments. The report includes the measured mesh non-orthogonality, aspect ratio, skewness, and cell-volume range from `checkMesh`. The numerical checks cover the final SIMPLE residuals, load variation in the final 20 iterations, and agreement between integrated exported surface pressures and the OpenFOAM pressure loads.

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

## Recorded example

OpenCFD OpenFOAM v2512, two MPI ranks, 20 × 15 × 40 m building, 270° wind, reference speed 20 m/s at 40 m, roughness length 0.1 m, and density 1.225 kg/m³.

| Cells | SIMPLE iterations | Along-wind force | Overturning moment |
| ---: | ---: | ---: | ---: |
| 34,617 | 400 | 135.98 kN | 3.107 MN·m |
| 120,800 | 480 | 144.65 kN | 3.345 MN·m |

Both runs passed the numerical checks. Refinement increased the along-wind force by 6.4% and the overturning moment by 7.6%, so grid independence remains open. These values are references for reproducing the implementation. Physical validation requires measured data at matched conditions.

## Benchmark work

1. Run an empty-domain case to compare the incoming and downstream mean velocity and turbulence profiles at the intended building location.
2. Select a published isolated-building wind-tunnel dataset with documented geometry, inflow, reference height, reference pressure, and tap positions. Record the dataset source and terms.
3. Match the setup and compare pressure coefficients at the measured taps and available global force and moment coefficients. Report uncertainty in both the measurements and the model comparison.
4. Run at least three systematically refined meshes and record the mesh metrics, wall treatment, and changes in the quantities of interest. Report the remaining sensitivity and any differences between wind directions.

The current steady RANS workflow produces mean loads. Peak cladding pressures, fluctuating structural loads, and code-based design checks require dedicated methods and validation.
