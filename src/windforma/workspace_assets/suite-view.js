(() => {
  "use strict";

  const root = document.querySelector("[data-suite]");
  const Charts = window.WindformaCharts;
  if (!root || !Charts) return;
  const GRAVITY = 9.80665;
  const format = Charts.format;

  function driftChart(suite, axis) {
    const host = document.querySelector(`[data-chart="suite-drift-${axis}"]`);
    if (!host) return;
    const mean = suite.statistic.rule === "mean";
    const profile = pick => suite.levels.map(level => [pick(level.peak_drift_ratio[axis]) * 100, level.z_m]);
    const references = [];
    const twice = suite.statistic.components_exchanged;
    let note = `Peak drift ratio of each of the ${suite.records.length} records${twice ? ", the larger of its two runs" : ""}, their mean and their largest value`;
    if (suite.drift_check) {
      const limit = suite.drift_check.limit_pct;
      const largest = Math.max(...suite.levels.map(level => level.peak_drift_ratio[axis].largest * 100));
      if (largest >= limit * 0.4) references.push({ axis: "x", value: limit, label: `Limit ${format(limit, 3)} %`, text: `${format(limit, 3)} %` });
      else note += ` · the ${format(limit, 3)} % limit lies beyond this scale`;
    }
    Charts.chart(host, {
      title: `Story drift along ${axis.toUpperCase()}`,
      subtitle: note,
      description: `Peak story drift ratio along ${axis.toUpperCase()} in percent against height for every record, with the mean and the largest value of the suite.`,
      xLabel: "Drift ratio (%)", yLabel: "Story top height (m)", scan: "y", scanLabel: "Height (m)", valueUnit: " %",
      xDigits: 4, yDigits: 1, xZero: true, yZero: true, xGrid: true, tall: true, mutedLabel: "Each record",
      references,
      series: [
        ...suite.records.map((record, index) => ({ name: record.name, muted: true, points: profile(values => values.values[index]) })),
        { name: mean ? "Mean · design value" : "Mean", slot: 1, markers: mean, dash: !mean, points: profile(values => values.mean) },
        { name: mean ? "Largest" : "Largest · design value", slot: 2, markers: !mean, dash: mean, points: profile(values => values.largest) },
      ],
    });
  }

  function spectraChart(suite) {
    const host = document.querySelector('[data-chart="suite-spectra"]');
    if (!host) return;
    const scaling = suite.spectrum_scaling;
    const source = scaling || suite.response_spectra;
    const curve = (values, factor = 1) => source.period_s.map((period, index) => [period, values[index] * factor / GRAVITY]);
    const series = [
      ...source.record_pseudo_acceleration_m_s2.map((values, index) => ({ name: suite.records[index].name, muted: true, points: curve(values) })),
      { name: "Average of the suite", slot: 1, points: curve(source.mean_pseudo_acceleration_m_s2) },
    ];
    const references = [];
    let subtitle = scaling ? "" : `Each record and their average at ${format(source.damping_ratio * 100, 1)} % damping`;
    if (scaling) {
      const level = scaling.target.required_ratio;
      const [low, high] = scaling.period_range_s;
      series.push({ name: level === 1 ? "Design spectrum" : `Required level, ${format(level * 100, 1)} % of the design spectrum`, slot: 2,
        dash: true, points: curve(scaling.target_pseudo_acceleration_m_s2, level) });
      references.push({ axis: "x", value: low, label: "Scaling period range", text: `From ${format(low, 2)} s`, extend: false },
        { axis: "x", value: high, text: `to ${format(high, 2)} s`, extend: false });
      subtitle = `All at ${format(scaling.target.damping_ratio * 100, 1)} % damping · scale factors ${format(Math.min(...scaling.factors), 3)} to ${format(Math.max(...scaling.factors), 3)}`;
      if (scaling.controlling_period_s) subtitle += ` · closest at ${format(scaling.controlling_period_s, 2)} s`;
    }
    Charts.chart(host, {
      title: scaling ? "Scaled records against the design spectrum" : "Response spectra of the records",
      subtitle,
      description: "Pseudo-acceleration spectrum in g against period for every record of the suite, their average and the design level.",
      xLabel: "Period (s)", yLabel: "Pseudo-acceleration (g)", valueUnit: " g", xDigits: 2, yDigits: 3, yZero: true, xTight: true,
      mutedLabel: scaling && scaling.combination === "srss" ? "Each record, X and Y combined" : "Each record",
      references, series,
    });
  }

  fetch(root.dataset.suite, { credentials: "same-origin" })
    .then(response => response.ok ? response.json() : Promise.reject(new Error("unavailable")))
    .then(suite => {
      for (const axis of ["x", "y"]) driftChart(suite, axis);
      spectraChart(suite);
    })
    .catch(() => {
      for (const host of document.querySelectorAll('[data-chart^="suite-"]')) host.textContent = "The charts could not be loaded.";
    });
})();
