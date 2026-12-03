# Changelog

## 0.3.0 engineering preview

- Open the bundled tower pressure viewer offline from a single HTML file with both original surface pressure tables. [Download the interactive example](https://github.com/concrete-sangminlee/windforma/releases/download/v0.3.0/windforma-tower.html)
- Locate the minimum and maximum surface Cp on steady STL cases. The viewer marks the face and links its coordinates and gauge pressure to the corresponding row in the original pressure CSV. [Example](docs/workspace.md#locate-the-minimum-or-maximum-surface-cp)

## 0.2.0 engineering preview

- Start with a solved, 40 m tower in the browser. Inspect native pressure samples, compare the effect of surroundings and rerun the example in OpenFOAM v2512.
- Follow each signed story extreme to a complete structural load case. The bundled 45°, 135° and 270° cases passed numerical screening and independent OpenSees checks.
- Calculate supported KDS and ASCE wall pressures and KDS flat-roof uplift using traceable worksheets with downloadable inputs and results.
- Review published benchmark scope for AIJ mean flow, TPU facade pressures and UF unsteady forces. The validation guide includes measured discrepancies and reproduction commands.
- Windforma adopts Apache License 2.0. The wheel and source archive include the historical MIT notice.

[Download the engineering preview](https://github.com/concrete-sangminlee/windforma/releases/tag/v0.2.0) · [Validation evidence](docs/validation.md) · [License](LICENSE)
