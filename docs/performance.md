# Performance checks

## Pressure tap lookup

```bash
python scripts/benchmark-pressure-taps.py
```

The deterministic benchmark searches 10,000 synthetic rectangular facade cells for 605 tap coordinates, including shared edges and corners. The indexed and full-scan strategies must return the same cells in the same order. The indexed timing includes building the index.

| Lookup strategy | Median of three local runs |
| --- | ---: |
| Full scan per tap | 4.632 s |
| Indexed lookup | 0.063 s |

The indexed lookup was about 74× faster on this workload. A separate sample of two tap locations on the saved TPU OpenFOAM case produced byte-identical reports before and after the change. The benchmark measures the Python search stage. Mesh generation, solving, and reading VTP files have their own costs.

## Opening the STL viewer

The geometry opens immediately with the target, surroundings, and wind arrow. The browser requests pressure samples when **Surface Cp samples** is enabled and reuses that response while the page is open.

For the 53,349-cell, 45° OpenFOAM example with surroundings from the [workspace walkthrough](workspace.md), 25 requests to the initial geometry endpoint on the same local server gave the following measurements.

| Initial response | Body size | Median response time |
| --- | ---: | ---: |
| Geometry with pressure samples | 26,716 bytes | 5.79 ms |
| Geometry with pressure samples loaded on demand | 1,771 bytes | 1.62 ms |

To measure your own solved STL case, start `windforma workspace` and request `/shape?name=YOUR_CASE` for geometry or `/shape?name=YOUR_CASE&layer=pressure` for pressure. Response times here cover the local HTTP request. Browser drawing time and solver time are separate measurements.
