# Verify a pressure load export in OpenSees

Use the solved 40 m tower to trace load transfer from native OpenFOAM wall pressures to four structural nodes and a fixed support. In the sidebar, choose **Load import check**, or **Solved example → OpenSees verification**, to see the signed results and download the calculation record. The bundled record opens with a standard Windforma installation.

![Windforma showing the tower's base shear, overturning moment, four signed story checks and support reactions](images/workspace-structural-import.jpg)

## Reproduce the calculation

From the repository root, use a virtual environment with CPython 3.12 on Linux x86-64, the platform exercised in CI. Install the optional structural solver and run the check on the original example files.

```bash
python -m pip install '.[structural]'
tower=src/windforma/workspace_assets/examples/tower
windforma verify-story-import "$tower" "$tower/story-loads.csv" "$tower/trapezoid-stories.csv" > verification.json
```

For a new steady STL solve, open **Case results → Story loads**, calculate the export with your node schedule, then choose **Verify in OpenSees**. Keep **Structural loads CSV**, the original schedule and **Download OpenSees record JSON** together. On the command line, supply the solved case directory, exported CSV and original schedule in that order. Use `--load-case NAME` with a directional CSV and point the command at the corresponding direction's case. A completed check returns status 0 on agreement and 2 on discrepancies. Invalid inputs or unavailable solver dependencies return status 1.

The JSON records the engine versions, load case, tolerances, all signed vectors, CFD numerical screening status and SHA-256 fingerprints of both CSV inputs, the native pressure surface, the audited face table and the solver summary. OpenSeesPy is an optional, separately installed dependency with its own terms for commercial distribution. [OpenSeesPy licensing](https://github.com/zhuminjie/OpenSeesPyDoc/blob/master/index.rst)

## How the check works

1. Read the final target-building VTP, including face geometry and kinematic pressure. Multiply by the case air density to obtain pascals. Match face count, centres, oriented areas and pressures to the fingerprinted OpenFOAM face table.
2. Integrate each face across the scheduled heights. The verifier uses triangle area fractions and their first moments below each elevation. Subtract consecutive integrals to recover the force and moment for each story. Translate each moment to its specified attachment node.
3. Apply the six exported CSV components at each node of a 3D, linear-elastic OpenSees cantilever with six degrees of freedom per node. Sum adjacent element-end actions to recover the imported load independently at every free node. Node elevations must increase from a fixed base at ground level. The JSON lists the reference section and stiffness.
4. Translate the support moment to the global origin using the support position crossed with its reaction force. Compare the signed reaction to the opposing pressure resultant, including the pressure component printed by the native OpenFOAM forces function.

Each signed story component must agree within an absolute tolerance of 0.00001 N or N·m plus a relative tolerance of 10⁻⁸. Native OpenFOAM resultant errors use the largest absolute component difference divided by reference dynamic pressure times projected bounding-box area for forces, and by that force scale times building height for moments. Both normalized errors must be at most 10⁻⁴.

## Reference result

| Quantity | 45° surrounded tower |
| --- | ---: |
| Target pressure faces | 205 |
| Verified story components | 24 of 24 |
| Horizontal base shear magnitude | 262.081 kN |
| Overturning magnitude at the model origin | 5.675409 MN·m |
| Applied torsion about the global vertical axis | −93.826 kN·m |
| Native OpenFOAM force coefficient difference | 8.16 × 10⁻⁸ |
| Native OpenFOAM moment coefficient difference | 1.25 × 10⁻⁷ |

The base lies at (2.5, −1.5, 0) m. The reaction in the report carries the support sign. Base shear is the horizontal resultant, and overturning combines the two horizontal moment components at the model origin. In the regression test, adding 20 kN·m of torsion to one story and subtracting it from the next preserves the overall reaction. Both affected stories correctly fail the import check.

This example verifies the transfer of mean external pressure loads from the computed flow field. Follow the same simultaneous load into an illustrative cantilever to check modal frequencies, displacement and drift. Capacity, peak gusts, viscous forces and code load combinations require separate evidence. [Building response verification](building-response.md)

[Reference inputs and signed JSON record](../src/windforma/workspace_assets/examples/tower) · [OpenSees elastic beam-column element](https://github.com/zhuminjie/OpenSeesPyDoc/blob/master/src/elasticBeamColumn.rst)
