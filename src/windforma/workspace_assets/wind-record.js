const traceCanvas = document.querySelector("[data-wind-trace]");
const trace = JSON.parse(traceCanvas.dataset.windTrace);
const themeColor = (name, fallback) => window.WindformaTheme ? window.WindformaTheme.color(name, fallback) : fallback;

function drawWindTrace() {
  const width = traceCanvas.clientWidth;
  if (width <= 0) return;
  const height = 200;
  const ratio = window.devicePixelRatio || 1;
  traceCanvas.width = Math.round(width * ratio);
  traceCanvas.height = Math.round(height * ratio);
  const ctx = traceCanvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.font = "12px system-ui, sans-serif";
  const format = value => Number(value.toPrecision(4)).toString();
  const values = trace.points.map(point => point[1]);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const pad = (high - low) * 0.12 || Math.max(0.1, Math.abs(low) * 0.02);
  const bottom = height - 30;
  const top = 22;
  const left = Math.max(42, ctx.measureText(format(low)).width + 12, ctx.measureText(format(high)).width + 12);
  const right = width - 12;
  const start = trace.points[0][0];
  const end = trace.points[trace.points.length - 1][0];
  const x = t => left + (t - start) / (end - start) * (right - left);
  const y = v => bottom - (v - low + pad) / (high - low + 2 * pad) * (bottom - top);
  if (trace.window) {
    ctx.fillStyle = themeColor("--warning-soft", "#f7df99");
    ctx.fillRect(x(trace.window[0]), top, Math.max(2, x(trace.window[1]) - x(trace.window[0])), bottom - top);
  }
  ctx.strokeStyle = themeColor("--chart-axis", "#71868b");
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(left, y(trace.mean));
  ctx.lineTo(right, y(trace.mean));
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.strokeStyle = themeColor("--series-1", "#076e67");
  ctx.lineWidth = 2;
  ctx.beginPath();
  trace.points.forEach(([time, speed], i) => {
    if (i === 0) ctx.moveTo(x(time), y(speed));
    else ctx.lineTo(x(time), y(speed));
  });
  ctx.stroke();
  ctx.fillStyle = themeColor("--chart-text", "#344c52");
  ctx.fillText("m/s", 3, 14);
  ctx.textAlign = "right";
  ctx.fillText(format(high), left - 6, y(high) + 4);
  if (low !== high) ctx.fillText(format(low), left - 6, y(low) + 4);
  ctx.fillText(format(end) + " s", right, bottom + 20);
  ctx.textAlign = "left";
  ctx.fillText(format(start) + " s", left, bottom + 20);
}

new ResizeObserver(drawWindTrace).observe(traceCanvas);
if (window.WindformaTheme) window.WindformaTheme.onChange(drawWindTrace);
