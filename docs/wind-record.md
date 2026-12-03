# Review a wind velocity record

On the workbench home page, choose **Wind record → Explore a synthetic record**. The 32 samples are a repeating longitudinal velocity at 10 m height with one sample per second. The mean is 10.000 m/s, the turbulence intensity is 12.247%, and the largest three-sample average is 11.333 m/s. The first window attaining that maximum contains the samples at 7, 8 and 9 seconds. [Download the example CSV](../src/windforma/workspace_assets/wind-record.csv)

![Wind record showing the mean, turbulence intensity, integral scale and highlighted three-second window](images/workspace-wind-record.jpg)

For simultaneous measurements at two locations, choose **Compare paired probes**. [Review their frequency-dependent coherence](wind-coherence.md)

## Use a measurement

Choose a CSV with columns `time_s,along_wind_m_s`. Supply the signed horizontal velocity component along the mean wind at one instrument, using seconds and metres per second. Select the dataset type and enter the station or citation and height above ground. Enter an optional averaging duration, then choose **Analyze wind record**. Select **Download analysis JSON** beside the results to save full precision, the original file's SHA-256 digest and window times. Choose a stationary period representative of the approach flow.

For the same result in a terminal, run the following command from the directory containing the CSV.

```sh
windforma wind-record wind-record.csv --kind synthetic --source "Periodic velocity example" --height-m 10 --window-s 3
```

The input must have a positive mean and 8 to 131,072 finite, equally spaced samples. The upload limit is 16 MiB. A missing timestamp or duplicate cannot be silently filled. The averaging window must contain a whole number of samples, with a duration of sample count × sample interval.

The trace marks the maximizing window and preserves the minimum and maximum velocity of each display bin. Up to 258 points are drawn. The statistics use the complete record.

## Read the result

- **Turbulence intensity** is the population standard deviation of the along-wind component divided by its record mean. The UI displays a percentage and JSON stores a fraction.
- **Integral time** uses the zero-padded FFT autocorrelation of the demeaned signal, normalized by its zero-lag energy. Windforma integrates with trapezoids to the first interpolated zero within one quarter of the record. Under Taylor’s frozen-turbulence hypothesis, the longitudinal length is the integral time times the record mean. A constant signal or a record without a resolved crossing produces a reason and empty length fields.
- **Maximum window mean** is the largest moving average actually observed in this record. The JSON identifies the first attaining window and its ratio to the full-record mean. Estimating an annual exceedance probability or a design return level requires a separate wind-climate analysis.

## Reproduce the external example

Cheynet’s published example contains simulated velocities at 20 points on a horizontal line at a height of 60 m. Each point has 36,001 samples at 10 Hz. The example specifies a target longitudinal length of 200 m. Applying Windforma separately to each along-wind component gave a median of **193.26 m**, with node estimates from **157.72 to 290.44 m**. These are 20 spatially related realizations of a synthetic wind field. They illustrate record-to-record variation. [Upstream example](https://github.com/ECheynet/TurbulenceLengthScales/blob/84f03713e32e25cacb03505c869df01283c596ba/Example_integral_length_scales.mlx)

The verification script checks every node against direct time-domain sums for integral time, length and turbulence intensity, and an independent convolution for the maximum 3 s mean. The relative tolerance is 10⁻⁹ with absolute tolerance 10⁻¹⁰. Windforma subtracts the record mean and interpolates the zero crossing. The upstream MATLAB estimator also removes a linear trend, so its sample estimates can differ.

From the tagged source checkout, install the optional SciPy dependency and run the following commands. The script verifies the external file checksum before reading its arrays.

```sh
python -m pip install '.[tpu]'
curl -fL https://raw.githubusercontent.com/ECheynet/TurbulenceLengthScales/84f03713e32e25cacb03505c869df01283c596ba/data.mat -o wind-reference.mat
OPENBLAS_NUM_THREADS=1 python scripts/check-wind-record-reference.py wind-reference.mat
```
