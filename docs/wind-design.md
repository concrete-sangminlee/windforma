# Wind design worksheets

Use **Wind design** in the workspace or `windforma design-wind` to calculate reference velocity pressures, signed enclosed-wall strip loads and [exterior wall cladding envelopes](#exterior-wall-cladding). The edition-specific records trace the basic wind speed, evaluation levels, coefficients, pressure reference heights and units.

![Windforma wind design worksheet showing the edition, velocity pressure profile and signed wall strips](images/workspace-wind-design.jpg)

| Input or step | KDS 41 12 00:2022 | ASCE/SEI 7-22 |
| --- | --- | --- |
| Site basic wind speed | 500-year, 10-minute mean at 10 m in terrain C, selected under §5.5.2 | Risk-category strength-level 3-second gust at 10 m in Exposure C |
| Height factor | Windforma evaluates the selected terrain with the piecewise profile in Tables 5.5-2 and 5.5-3, through its gradient height | Enter the checked Kz at each requested height |
| Other speed or pressure factors | Supply the directionality and topographic speed factors. Windforma applies the importance class from Table 5.5-5 and density 1.225 kg/m³ | Supply Kzt and Ke. The selected risk category identifies the map used to select V |
| Velocity pressure in Pa | $q_H = \tfrac{1}{2}\rho(V_0 K_D K_{zr} K_{zt} I_W)^2$ at mean roof height | $q_z = 0.613 K_z K_{zt} K_e V^2$ at each evaluation level |
| Enclosed walls | Eq. (5.2-1), $p = G_D q_H(C_{pe}-C_{pi})$. All wall roles use the roof reference pressure | Directional wall equation, $p = K_d(q G C_p - q_h(GC_{pi}))$. Select $q_z$ for windward and $q_h$ for leeward and side walls |
| Strip quantity | Multiply signed pressure by the applicable effective projected area | Multiply signed pressure by the applicable tributary wall area |

The KDS basic-wind basis follows the operative §5.5.2 and Figure 5.5-1 of the 2022 edition. In the KDS worksheet, the uniform input `topographic_speed_factor` applies over the reported pressure profile. In the ASCE worksheet, the uniform input `topographic_factor` applies over the reported profile. Use the pressure and terrain factors checked for the actual project and direction. [Korean Construction Standards Center](https://www.kcsc.re.kr/) · [ASCE 7](https://www.asce.org/publications-and-news/asce-7) · [ASCE Hazard Tool](https://www.ascehazardtool.org/)

The formulas have one site wind basis per worksheet. Set `wind_speed_basis` to the same edition identifier as `standard` after confirming how the speed was obtained. The worksheet keeps the gust averaging period and reference terrain in its calculation record.

## Prepare a worksheet

1. Copy the [KDS example](../src/windforma/workspace_assets/design-kds.toml) or [ASCE example](../src/windforma/workspace_assets/design-asce.toml). In the browser, choose an edition and open **Edit design inputs**.
2. Enter the site wind speed and its citation, wind-from bearing and mean roof height. Select the applicable terrain or exposure and enter the demonstrated factor fields using project-specific values. The example is a numerical demonstration with no site assignment.
3. Include the roof reference height in `[[levels]]`. For ASCE windward strips, include an explicit level and Kz at each assessment height used in `[[walls]]`.
4. For wall forces, enter the approved gust and internal coefficients in `[wall_case]`. Include their source and the signed external coefficient and effective area of each wall strip. Enter $GC_{pi}$ for ASCE and $C_{pi}$ for KDS. Preserve one simultaneous internal sign across all walls in each load case.
5. Review the sign conventions and export. Positive net pressure acts inward. The wall CSV reports a signed scalar strip load, using the area entered in the worksheet.

```bash
windforma design-wind wind-design.toml > wind-design.json
windforma design-wind wind-design.toml --format profile-csv > pressure-profile.csv
windforma design-wind wind-design.toml --format wall-csv > wall-strips.csv
```

The calculation record includes a SHA-256 fingerprint of the submitted worksheet. It covers one direction and the supplied wall elements. Check the adopted edition, local amendments, site wind speed source, minimum main-system loads, load combinations, torsion and dynamic response for the project.

The worksheet uses code-based pressure factors and coefficients. The separate [CFD validation workflow](tpu-validation.md) reports modeled mean pressures at their declared CFD reference dynamic pressure. The [story-load export](workspace.md#export-structural-loads) documents the CFD load transfer and its conservation check.

## Exterior wall cladding

In **Wind design**, choose **Wall cladding**, select an edition and open **Create wall cladding worksheet**. Enter the wind speed and its source, building dimensions, pressure factors and up to 12 components. **Load example inputs** fills the form for a demonstration. Confirm the applicable procedure before calculating. The result includes **Edit in form** and a **Worksheet TOML** download for the CLI. For larger schedules or workbooks that combine cladding and wall strips, use the TOML editor.

![KDS wall cladding form showing the wind speed source, reference factors and procedure inputs](images/workspace-guided-cladding.jpg)

**Inspect peak coefficients and raw pressures** shows the four signed exterior and interior combinations before the pressure minimum. **Wall cladding CSV** provides one row per component and direction with both its raw governing pressure and its signed design force. The calculation JSON retains every combination, code references and the factor values used.

![Windforma wall cladding worksheet with KDS design pressure peaks, corner and field components, and signed forces](images/workspace-wall-cladding.jpg)

| Item | KDS 41 12 00:2022 | ASCE/SEI 7-22 |
| --- | --- | --- |
| Worksheet | [KDS exterior wall example](../src/windforma/workspace_assets/cladding-kds.toml) | [ASCE exterior wall example](../src/windforma/workspace_assets/cladding-asce.toml) |
| Scope | Regular enclosed flat-roof or gable-roof buildings meeting §5.4. Enter the reference height and the least horizontal dimension | Enclosed low-rise buildings within Chapter 30 Part 1. Mean roof height must be at most 18.3 m and at most the least horizontal dimension |
| Pressure basis | Uses `K_D = 1.0` under §5.5.3. Below 20 m, terrain A, B or C uses terrain C for cladding and terrain D retains terrain D. Supply topography for the cladding terrain | Uses the roof-height velocity pressure and the C&C directionality factor entered separately in `[cladding_case]` |
| Exterior coefficients | Selects zones 4 and 5 and interpolates on the logarithmic area axis of Tables 5.8-1 and 5.8-2①. The end values are held below the lower break and beyond 50 m² | Enter checked zone 4 or 5, effective wind area and both peak exterior coefficients with their project source. Use Fig. 30.3-1 for the wall selection |
| Internal coefficients | Select an enclosed leakage pattern from Table 5.8-9, or enter a checked signed pair and source with `internal_pressure = "specified"` | Uses the enclosed pair +0.18 and −0.18 from Table 26.13-1 |
| Net pressure | Below 20 m use Eq. (5.4-3). At 20 m and above use Eqs. (5.4-1) and (5.4-2). The Table 5.7-1① height factor applies to the positive exterior term only | Uses Eq. (30.3-1), $p = K_d q_h[(GC_p) - (GC_{pi})]$ |
| Minimum magnitude | 0.675 kPa under §5.4(2) | 0.770 kPa under §30.2.2 |
| Signed force area | The effective area $A_C$ entered for the member | The project tributary area entered as `loaded_area_m2`. Select the exterior coefficient using `effective_area_m2` |

For KDS zone selection, measure `corner_distance_m` to the closest edge of the component from the nearest vertical building corner. An element that reaches the corner zone uses the corner coefficient for the entire submitted component. Use one checked `height_m` per component up to the roof reference height and select a governing height if the element spans multiple levels. At and above 20 m, the positive exterior factor uses the boundary-layer start as its lower height and 0.8H as its upper height. Where those ranges overlap, the implementation holds the conservative boundary-layer-start value. The optional low-slope 10% wall coefficient reduction is omitted.

KDS built-in internal pressure patterns use the project’s reviewed enclosure classification. `one_wall_leaky`, `opposite_walls_leaky` and `adjacent_walls_leaky` refer to the named walls with the other surfaces sealed. `three_walls_or_all_surfaces_leaky` covers three adjacent leaky walls with other surfaces sealed, or leakage on every wall and the roof. `all_walls_leaky_roof_sealed` and `all_surfaces_sealed` cover the remaining enclosed entries. Check the opening and leakage thresholds in Table 5.8-9.

Set `scope_confirmed = true` after checking the applicable procedure. For KDS, that includes shape regularity, aerodynamic stability and the absence of channeling or upstream wake buffeting under §5.4. For ASCE, check Chapter 30 applicability and select coefficients and zones for the project’s actual effective wind area. The KDS values were checked against the 2022 standard. The ASCE formula and demonstration inputs were cross-checked against a public implementation. Verify the project selections against the adopted text. [Korean Construction Standards Center](https://www.kcsc.re.kr/) · [ASCE 7](https://www.asce.org/publications-and-news/asce-7) · [Public ASCE 7-22 wall coefficient implementation](https://github.com/iggalot/ASCE7-Wind-Load-Calculator/blob/HEAD/WindLoadCalculations/ASCE7/ASCE7_22/CC/Figure30_3_ASCE7_22/Figure30_3_1_ASCE7_22.cs)

```bash
windforma design-wind cladding-kds.toml --format cladding-csv > wall-cladding.csv
windforma design-wind cladding-kds.toml > wall-cladding.json
```

Positive design pressure acts inward and negative pressure acts outward. Results are wall-local scalar forces from the supplied direction and component area. Run the applicable project directions and review the separate simultaneous pressures and combinations for the structural system. The wall worksheet covers enclosed exterior walls. For the supported KDS roof case, see [flat-roof uplift](#kds-flat-roof-uplift).

### Check the example calculations

For the KDS corner panel, the building is 12 m high and 22 m wide in its least horizontal dimension. The corner width is 2.2 m, so the panel 0.4 m from the corner is in zone 5. Although the specified site terrain is B, the cladding reference uses terrain C. The height multiplier is $0.71(12^{0.15})$ and the other cladding speed factors are 1.0. At 36 m/s the roof velocity pressure is 843.300 Pa. For the 4 m² effective area, Table 5.8-2① gives the interpolated exterior coefficients +1.787379 and −2.374759. The sealed-building interior pair is 0.0 and −0.4. The governing pressures are +1.845 and −2.003 kPa after rounding. Both magnitudes exceed the 0.675 kPa floor. Multiplying by 4 m² gives +7.378 and −8.011 kN.

For the ASCE field panel, $q_h = 0.613(1.04)(1.0)(1.0)(36^2) = 826.226$ Pa. The supplied positive exterior coefficient is +0.83. The negative interior coefficient is −0.18, so the raw inward pressure is $0.85(826.22592)(0.83+0.18) = 709.315$ Pa. The 770 Pa minimum controls. The loaded area of 4.5 m² gives a design force of +3.465 kN, and the effective area of 4.645152 m² is used for the coefficient selection.

## KDS flat-roof uplift

Open **Wind design → Flat-roof uplift** for the KDS worked example. Choose **Create roof uplift worksheet** to enter a project, or **Load example inputs** within the form. Enter each panel’s full plan footprint, measured from the same roof corner, and its effective wind area. The result shows the roof zones, each panel’s signed force, and both internal-pressure cases. Download the TOML to reproduce the calculation from the command line.

```bash
windforma design-wind src/windforma/workspace_assets/roof-kds.toml --format roof-csv
```

The supported case is the exterior-suction branch for regular enclosed rectangular buildings with a flat roof, reference height below 20 m, and individual rectangular panels aligned to the roof axes. Confirm the §5.4 conditions on aerodynamic response, upstream channeling and wake buffeting. For Table 5.8-9, check enclosure classification, leakage and opening area on each surface under §5.8.2. Downward pressure, sloped roofs, parapet-specific treatments, footprints crossing zone boundaries, main-system loads and load combinations require separate review. [KDS 41 12 00:2022, §§5.4, 5.5 and 5.8, Korean Construction Standards Center](https://www.kcsc.re.kr/)

The procedure uses $q_H$ for cladding under §5.4.2, with $K_D=1$. Site terrain A, B or C uses terrain C for cladding. Terrain D retains D. Supply the topographic factor for that cladding terrain. For the least plan dimension $B$ and reference height $H$, the strip width is $a=\max(\min(0.1B,0.4H),0.04B,1\,\mathrm{m})$. A panel fully inside two perpendicular edge strips occupies zone 3. One strip gives zone 2, and the remaining interior gives zone 1. A panel may end exactly at a boundary. The worksheet rejects a footprint that straddles it.

The supported effective area is 0.5–50 m². For edge and corner panels, the calculation follows the constant branches and the straight segments on the logarithmic area axis of Table 5.8-2②(1). For field panels, the worksheet uses the small-area value through 1 m² and the large-area value from 20 m². Between these limits the printed field curve has several changes of slope. Enter the reviewed exterior suction coefficient at the actual effective area and record its source. The area used for force is the entered $A_C$ in Eq. (5.4-3).

### Worked uplift check

Take a 30 × 20 m flat roof with $H=10$ m. Three 1 × 1 m panels are centered at (15, 10), (15, 1) and (1, 1) m. The edge strip is 2 m wide. Assume a basic wind speed of 40 m/s, terrain C, importance class 1 and unit speed factors. The cladding design speed is 40 m/s and $q_H=0.5(1.225)(40^2)=980$ Pa. Two adjacent leaky walls and the other surfaces sealed give internal peak coefficients +0.40 and −0.60 under Table 5.8-9.

| Panel | Zone | Exterior suction coefficient | Net at internal +0.40 | Net at internal −0.60 | Governing force on 1 m² |
| --- | ---: | ---: | ---: | ---: | ---: |
| Field | 1 | −2.1 | −2.450 kPa | −1.470 kPa | −2.450 kN |
| Edge | 2 | −3.9 | −4.214 kPa | −3.234 kPa | −4.214 kN |
| Corner | 3 | −6.0 | −6.272 kPa | −5.292 kPa | −6.272 kN |

For the corner, $p=980[-6.0-(+0.40)]=-6272$ Pa. All three governing magnitudes exceed the §5.4(2) minimum of 675 Pa. Negative pressure acts upward on the flat roof. [Worked worksheet](../src/windforma/workspace_assets/roof-kds.toml)

![Plan with the three panel footprints and paired net pressures for both internal coefficients](images/kds-flat-roof-uplift.png)
