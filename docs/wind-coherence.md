# Compare two wind probes

Open **Wind record → Compare paired probes → Explore a known phase delay**. Probe B trails probe A by half a second. At 0.5 Hz a cycle lasts two seconds, so the expected phase is −90°. The example opens on that frequency. Use the arrow keys on **Frequency bin** to inspect the other bins.

![A selected frequency bin at 0.5 Hz with co-coherence zero, quadrature −1 and phase −90°](images/workspace-wind-coherence.jpg)

## Use synchronized measurements

1. Prepare two CSVs with `time_s,along_wind_m_s`, using seconds and metres per second. Both records must share a clock, a time origin, a cadence and a wind axis. Project the two horizontal velocity vectors onto the same direction before upload. A pair of independently reset time columns cannot establish synchronization.
2. Choose **Probe A CSV** for the reference instrument and **Probe B CSV** for the second one. Enter the source, dataset type, spacing in metres and orientation relative to the mean wind. The separation describes the measurement geometry. It does not impose a wind model on the result.
3. Choose **Compare wind probes**. The chart starts on the resolved bin with the highest geometric mean of the two autospectra. The yellow marker follows the frequency control. Read co-coherence, quadrature, magnitude squared and phase together.
4. Download **analysis JSON** for both source SHA-256 digests, segment settings and every bin, or **frequency CSV** for a spreadsheet. Data rows are in ascending frequency order. Empty values indicate unresolved quantities.

The CLI produces the same JSON. The example CSVs can be downloaded directly from the workspace page. [Probe A](../src/windforma/workspace_assets/wind-probe-a.csv) · [Probe B](../src/windforma/workspace_assets/wind-probe-b.csv)

```sh
windforma wind-coherence wind-probe-a.csv wind-probe-b.csv --source "Quarter-period delay" --kind synthetic --separation-m 10 --orientation longitudinal --segment-samples 32
```

## Interpret the estimates

Windforma subtracts the mean of each segment, applies a periodic Hann window with 50% overlap, then averages the two autospectra and the complex cross-spectrum. The normalized cross-spectrum is γ = ⟨conj(A) B⟩ / √(⟨|A|²⟩ ⟨|B|²⟩). Co-coherence and quadrature are its real and imaginary parts. Magnitude squared is |γ|². For B delayed by τ, the expected phase is −2πfτ modulo one cycle. Swapping the probes reverses the phase and quadrature signs. Phase at a single frequency cannot uniquely determine travel time.

Choose a power-of-two segment length from 8 to 4096 samples. Automatic selection uses the largest power of two up to 256 that leaves at least three overlapping segments. With sample interval Δt and segment length L, frequency bins are 1/(LΔt) apart. The report includes positive frequencies up to Nyquist. Longer segments resolve closer frequencies and reduce the number of averages. Overlapping segments are statistically dependent. These are point estimates. Weak coherence makes phase hard to interpret.

Each CSV is limited to 16 MiB and 131,072 samples. A time gap, different timestamp or unequal row count stops the calculation. The report gives the number of unused tail samples. A bin with power at or below 10⁻²⁴ of either channel’s own maximum positive-frequency power has empty results. Phase is also empty when |γ| ≤ 10⁻¹².

## External checks

The reference script uses SciPy's `csd` and `welch` independently. It compares frequency, co-coherence, quadrature, magnitude squared and wrapped phase at **all 272 positive frequency bins** in these two pairs, using absolute tolerance 10⁻¹⁰ and relative tolerance 10⁻⁹ for the normalized spectra.

| Pair | Input and interpretation | One checked frequency |
| --- | --- | --- |
| NWTC M5 field observations | First 128 ten-minute records on December 1, 2012, from 00:00 through 21:10 MST. Sonic speeds and wind directions at 74 and 119 m are projected onto the common mean horizontal flow axis. Nominal vertical spacing is 45 m. Seven 32-sample segments give 16 bins. These averages resolve low-frequency variation on this day. Turbulent fluctuations within each ten-minute interval are unavailable. [Source data](https://github.com/NatLabRockies/MetMastVis/blob/0c3dd87540471c061eb491c871fdb32e6dabd31b/example_data/2012_December.csv) | At 0.000104167 Hz, co-coherence is 0.994300 and quadrature is −0.009987. |
| Cheynet simulated wind field | The original 10 Hz longitudinal signals from nodes N1 and N2 at 60 m height, separated laterally by approximately 26.32 m. Each channel has 36,001 samples. 139 segments of 512 samples give 256 bins. [Source and generation example](https://github.com/ECheynet/TurbulenceLengthScales/blob/84f03713e32e25cacb03505c869df01283c596ba/Example_integral_length_scales.mlx) | At 0.0390625 Hz, co-coherence is 0.713099 and quadrature is 0.013660. |

![Measured M5 mast spectrum with co-coherence and quadrature for the 74 m and 119 m probes](images/workspace-m5-coherence.png)

To reproduce both checks from the tagged checkout, fetch the two public files. The script verifies their hashes before reading the records.

```sh
python -m pip install '.[tpu]'
curl -fL https://raw.githubusercontent.com/NatLabRockies/MetMastVis/0c3dd87540471c061eb491c871fdb32e6dabd31b/example_data/2012_December.csv -o m5-december.csv
curl -fL https://raw.githubusercontent.com/ECheynet/TurbulenceLengthScales/84f03713e32e25cacb03505c869df01283c596ba/data.mat -o wind-field.mat
python scripts/check-wind-coherence-reference.py m5-december.csv wind-field.mat
```
