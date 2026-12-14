(() => {
  "use strict";

  const root = document.querySelector("[data-spectrum]");
  const Charts = window.WindformaCharts;
  if (!root || !Charts) return;
  const format = Charts.format;
  const SHOWN = 1.5;
  const SHORTEST_SPAN_S = 2;

  function spectrumChart(report) {
    const host = document.querySelector('[data-chart="spectrum-modes"]');
    if (!host) return;
    const spectrum = report.spectrum;
    const axes = Object.keys(report.directions);
    const least = Number(root.dataset.markShare);
    const marked = axis => report.directions[axis].modes.filter(mode => mode.effective_mass_ratio >= least);
    const longest = Math.max(...axes.flatMap(axis => marked(axis).map(mode => mode.period_s)));
    const span = Math.max(SHORTEST_SPAN_S, SHOWN * longest);
    const curve = spectrum.period_s.map((period, index) => [period, spectrum.acceleration_g[index]]).filter(point => point[0] <= span);
    const series = [{ name: "Design spectrum", slot: 1, points: curve }];
    axes.forEach((axis, index) => {
      const scale = report.directions[axis].spectrum_scale;
      if (scale !== 1) series.push({ name: `Spectrum along ${axis.toUpperCase()}, × ${format(scale, 3)}`, muted: true,
        points: curve.map(point => [point[0], point[1] * scale]) });
      series.push({ name: `Modes along ${axis.toUpperCase()}`, slot: index + 2, marks: true,
        points: marked(axis).map(mode => [mode.period_s, mode.spectral_acceleration_g, {
          radius: 3 + 7 * Math.sqrt(mode.effective_mass_ratio),
          title: `Mode ${mode.mode} along ${axis.toUpperCase()}`,
          rows: [["Period", `${format(mode.period_s, 3)} s`], ["Spectral acceleration", `${format(mode.spectral_acceleration_g, 3)} g`],
            ["Share of the mass", `${format(mode.effective_mass_ratio * 100, 1)} %`],
            ["Base shear alone", `${format(Math.abs(mode.base_shear_n) / 1000, 0)} kN`]],
        }]) });
    });
    const corner = spectrum.sd1_g / spectrum.sds_g;
    Charts.chart(host, {
      title: "Where the modes sit on the design spectrum",
      subtitle: `${format(spectrum.damping_ratio * 100, 1)} % damping · plateau of ${format(spectrum.sds_g, 3)} g up to ${format(corner, 2)} s, then falling with the period`,
      hint: "point at a dot to read its mode",
      description: "Design spectral acceleration in g against period, with a dot at the period of every vibration mode that moves at least one percent of the mass.",
      xLabel: "Period (s)", yLabel: "Spectral acceleration (g)", valueUnit: " g", xDigits: 2, yDigits: 3, yZero: true, xTight: true,
      mutedLabel: "Spectrum of a direction with its own scale factor",
      series,
    });
  }

  function driftChart(report) {
    const host = document.querySelector('[data-chart="spectrum-drift"]');
    if (!host) return;
    const references = [];
    let note = "Combined peak drift ratio at the plan edge that moves most, elastic";
    if (report.accidental_torsion) note += ", with accidental torsion";
    if (report.drift_check) {
      const limit = report.drift_check.limit_pct;
      const most = Math.max(...report.drift_check.intervals.map(row => row.drift_pct));
      if (most >= limit * 0.4) references.push({ axis: "x", value: limit, label: `Limit ${format(limit, 3)} %`, text: `${format(limit, 3)} %` });
      else note += ` · the ${format(limit, 3)} % limit lies beyond this scale`;
    }
    Charts.chart(host, {
      title: "Story drift",
      subtitle: note,
      description: "Combined peak story drift ratio in percent against height for each analysed direction.",
      xLabel: "Drift ratio (%)", yLabel: "Story top height (m)", scan: "y", scanLabel: "Height (m)", valueUnit: " %",
      xDigits: 4, yDigits: 1, xZero: true, yZero: true, xGrid: true, tall: true,
      references,
      series: Object.keys(report.directions).map(axis => ({ name: `${axis.toUpperCase()} direction`, slot: axis === "x" ? 1 : 2, markers: true,
        points: report.levels.map(level => [level.drift_ratio[axis].value * 100, level.z_m]) })),
    });
  }

  function shearChart(report) {
    const host = document.querySelector('[data-chart="spectrum-shear"]');
    if (!host) return;
    const steps = axis => report.levels.flatMap(level => [[level.story_shear_n[axis] / 1000, level.z_m - level.height_m],
      [level.story_shear_n[axis] / 1000, level.z_m]]);
    Charts.chart(host, {
      title: "Story shear",
      subtitle: "Combined peak force carried by the columns of each story, elastic",
      description: "Combined peak story shear in kilonewtons against height for each analysed direction.",
      xLabel: "Story shear (kN)", yLabel: "Height (m)", scan: "y", scanLabel: "Height (m)", valueUnit: " kN",
      xDigits: 0, yDigits: 1, xZero: true, yZero: true, xGrid: true,
      series: Object.keys(report.directions).map(axis => ({ name: `${axis.toUpperCase()} direction`, slot: axis === "x" ? 1 : 2, points: steps(axis) })),
    });
  }

  fetch(root.dataset.spectrum, { credentials: "same-origin" })
    .then(response => response.ok ? response.json() : Promise.reject(new Error("unavailable")))
    .then(report => {
      spectrumChart(report);
      driftChart(report);
      shearChart(report);
    })
    .catch(() => {
      for (const host of document.querySelectorAll('[data-chart^="spectrum-"]')) host.textContent = "The charts could not be loaded.";
    });
})();
