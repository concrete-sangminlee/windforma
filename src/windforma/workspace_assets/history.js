const historyPanel = document.querySelector("[data-history-url]");
const historyCanvas = historyPanel.querySelector("canvas");
const plot = historyCanvas.getContext("2d");
const historyStatus = historyPanel.querySelector("[data-history-status]");
const filters = [...historyPanel.querySelectorAll("[data-series]")];
const seriesColors = [["--series-1", "#146455"], ["--series-2", "#954617"], ["--series-3", "#37558d"]];
const themeColor = (name, fallback) => window.WindformaTheme ? window.WindformaTheme.color(name, fallback) : fallback;
let series;

function logResidual(value) { return Math.log10(Math.max(value, 1e-12)); }

function drawHistory() {
  if (!plot || !series) return;
  const size = historyCanvas.getBoundingClientRect();
  const ratio = Math.min(devicePixelRatio, 2);
  const width = Math.round(size.width * ratio);
  const height = Math.round(size.height * ratio);
  if (width <= 120 || height === 0) return;
  if (historyCanvas.width !== width || historyCanvas.height !== height) {
    historyCanvas.width = width;
    historyCanvas.height = height;
  }
  plot.clearRect(0, 0, width, height);
  const bounds = {left: 49 * ratio, right: width - 16 * ratio, top: 16 * ratio, bottom: height - 41 * ratio};
  const start = series[0][0];
  const end = series[series.length - 1][0];
  const residuals = series.flatMap(([, ...values]) => values.map(logResidual));
  const upper = Math.ceil(Math.max(...residuals));
  const lower = Math.min(upper - 1, Math.floor(Math.min(...residuals)));
  const x = (index) => bounds.left + (index - start) / Math.max(1, end - start) * (bounds.right - bounds.left);
  const y = (value) => bounds.bottom - (value - lower) / (upper - lower) * (bounds.bottom - bounds.top);
  plot.font = `${11 * ratio}px system-ui`;
  plot.fillStyle = themeColor("--chart-text", "#495d64");
  plot.strokeStyle = themeColor("--chart-grid", "#ccd9db");
  plot.lineWidth = ratio;
  plot.textAlign = "right";
  plot.textBaseline = "middle";
  for (let power = lower; power <= upper; power += Math.max(1, Math.ceil((upper - lower) / 6))) {
    const height = y(power);
    plot.beginPath();
    plot.moveTo(bounds.left, height);
    plot.lineTo(bounds.right, height);
    plot.stroke();
    plot.fillText(`1e${power}`, bounds.left - 6 * ratio, height);
  }
  plot.textBaseline = "top";
  plot.textAlign = "center";
  const labels = new Set([start, Math.round((start + end) / 2), end]);
  for (const number of labels) plot.fillText(number.toLocaleString("en-US"), x(number), bounds.bottom + 5 * ratio);
  plot.fillText("Iteration", (bounds.left + bounds.right) / 2, bounds.bottom + 22 * ratio);

  filters.forEach((checkbox, index) => {
    if (!checkbox.checked) return;
    plot.strokeStyle = themeColor(...seriesColors[index]);
    plot.lineWidth = 2 * ratio;
    plot.beginPath();
    for (let row = 0; row < series.length; row++) {
      const point = series[row];
      const px = x(point[0]);
      const py = y(logResidual(point[index + 1]));
      if (row === 0) plot.moveTo(px, py);
      else plot.lineTo(px, py);
    }
    plot.stroke();
  });
}

if (plot) {
  new ResizeObserver(drawHistory).observe(historyCanvas);
  if (window.WindformaTheme) window.WindformaTheme.onChange(drawHistory);
  filters.forEach((checkbox) => checkbox.addEventListener("change", drawHistory));
  fetch(historyPanel.dataset.historyUrl).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load convergence history.");
    series = data.samples;
    const [last, velocity, pressure, turbulence] = data.last;
    const sample = series.length < data.total_iterations ? ` · ${series.length} samples shown` : "";
    historyStatus.textContent = `Final iteration ${last} · U ${velocity.toExponential(2)} · p ${pressure.toExponential(2)} · k·ε ${turbulence.toExponential(2)}${sample}`;
    drawHistory();
  }).catch(error => { historyStatus.textContent = `Unable to display convergence history. ${error.message}`; });
} else {
  historyStatus.textContent = "The browser cannot draw convergence history.";
}
