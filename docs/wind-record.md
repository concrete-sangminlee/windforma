# Review a wind velocity record

On the workbench home page, choose **Wind record → Explore a synthetic record**. The 32 samples are a repeating longitudinal velocity at 10 m height with one sample per second. The mean is 10.000 m/s, the turbulence intensity is 12.247%, and the largest three-sample average is 11.333 m/s. The first window attaining that maximum contains the samples at 7, 8 and 9 seconds. [Download the example CSV](../src/windforma/workspace_assets/wind-record.csv)

![Wind record showing the mean, turbulence intensity, integral scale and highlighted three-second window](images/workspace-wind-record.jpg)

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
