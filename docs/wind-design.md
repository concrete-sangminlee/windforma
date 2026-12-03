# Wind design worksheets

Use **Wind design** in the workspace or `windforma design-wind` to calculate reference velocity pressures and signed enclosed-wall strip loads. The edition-specific records trace the basic wind speed, evaluation levels, coefficients, pressure reference heights and units.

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

The calculation record includes a SHA-256 fingerprint of the submitted worksheet. It covers one direction and the supplied wall strips. The KDS implementation was checked against the 2022 text. The ASCE implementation was cross-checked for the velocity-pressure form and directionality placement against public implementations, and the full publisher text requires access outside this environment. Check the adopted edition, local amendments, project-specific maps, minimum loads, load combinations, torsion, dynamic response, roof and cladding procedures separately.

The worksheet uses code-based pressure factors and coefficients. The separate [CFD validation workflow](tpu-validation.md) reports modeled mean pressures at their declared CFD reference dynamic pressure. The [story-load export](workspace.md#export-structural-loads) documents the CFD load transfer and its conservation check.
