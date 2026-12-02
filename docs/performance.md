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
