const panel = document.querySelector("[data-force-spectrum]");
const canvas = panel.querySelector("canvas");
const context = canvas.getContext("2d");
const range = panel.querySelector("[data-spectrum-range]");
const status = panel.querySelector("[data-spectrum-status]");
const bins = JSON.parse(panel.dataset.forceSpectrum);
const styles = [{ color: ["--series-1", "#146455"], dash: [] }, { color: ["--series-2", "#954617"], dash: [5, 4] }];
const themeColor = (name, fallback) => window.WindformaTheme ? window.WindformaTheme.color(name, fallback) : fallback;

function drawSpectrum() {
  const { width, height } = canvas.getBoundingClientRect();
  if (!context || width < 120 || !height) return;
  const ratio = Math.min(devicePixelRatio, 2);
  const pixelWidth = Math.round(width * ratio);
  const pixelHeight = Math.round(height * ratio);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);

  const lastFrequency = Number(range.value);
  const visible = bins.filter(row => row[0] <= lastFrequency);
  let low = Infinity;
  let high = -Infinity;
  for (const [, model, reference] of visible) {
    for (const value of [model, reference]) {
      if (value <= 0) continue;
      const power = Math.log10(value);
      low = Math.min(low, power);
      high = Math.max(high, power);
    }
  }
  status.hidden = high !== -Infinity;
  if (!status.hidden) {
    status.textContent = "No non-zero spectral density in this frequency range.";
    return;
  }

  const top = Math.ceil(high);
  const bottom = Math.min(top - 1, Math.floor(low));
  const bounds = { left: 54, right: width - 22, top: 15, bottom: height - 38 };
  const x = value => bounds.left + value / lastFrequency * (bounds.right - bounds.left);
  const y = power => bounds.bottom - (power - bottom) / (top - bottom) * (bounds.bottom - bounds.top);
  context.font = "11px system-ui";
  context.fillStyle = themeColor("--chart-text", "#495d64");
  context.strokeStyle = themeColor("--chart-grid", "#ccd9db");
  context.setLineDash([]);
  context.lineWidth = 1;
  context.textAlign = "right";
  context.textBaseline = "middle";
  const tickSpacing = Math.max(1, Math.ceil((top - bottom) / 5));
  for (let tick = bottom; tick <= top; tick += tickSpacing) {
    const position = y(tick);
    context.beginPath();
    context.moveTo(bounds.left, position);
    context.lineTo(bounds.right, position);
    context.stroke();
    context.fillText(`1e${tick}`, bounds.left - 6, position);
  }
  context.textAlign = "center";
  context.textBaseline = "top";
  for (const tick of [0, lastFrequency / 2, lastFrequency]) {
    context.fillText(tick.toLocaleString("en-US", { maximumSignificantDigits: 5 }), x(tick), bounds.bottom + 5);
  }
  context.fillText("Model frequency (Hz)", (bounds.left + bounds.right) / 2, bounds.bottom + 22);

  for (const [index, style] of styles.entries()) {
    context.strokeStyle = themeColor(...style.color);
    context.lineWidth = 2;
    context.setLineDash(style.dash);
    context.beginPath();
    let connected = false;
    for (const row of visible) {
      const value = row[index + 1];
      if (value <= 0) {
        connected = false;
        continue;
      }
      if (connected) context.lineTo(x(row[0]), y(Math.log10(value)));
      else context.moveTo(x(row[0]), y(Math.log10(value)));
      connected = true;
    }
    context.stroke();
  }
}

if (context) {
  new ResizeObserver(drawSpectrum).observe(canvas);
  range.addEventListener("change", drawSpectrum);
  if (window.WindformaTheme) window.WindformaTheme.onChange(drawSpectrum);
} else {
  status.hidden = false;
  status.textContent = "Use the spectrum tables below when the chart is unavailable.";
}
