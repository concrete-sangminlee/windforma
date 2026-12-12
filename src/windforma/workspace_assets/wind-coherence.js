const analysis = JSON.parse(document.querySelector("[data-coherence]").dataset.coherence);
const bins = analysis.bins;
const canvas = document.getElementById("coherence-plot");
const control = document.getElementById("coherence-bin");
const reading = document.getElementById("coherence-reading");
const format = value => value == null ? "unresolved" : String(Number(value.toPrecision(4)));

const themeColor = (name, fallback) => window.WindformaTheme ? window.WindformaTheme.color(name, fallback) : fallback;
const coefficient = value => value != null && Math.abs(value) < 1e-12 ? "0" : format(value);

function drawSpectrum() {
  const width = canvas.clientWidth;
  if (!width) return;
  const height = 200, left = 34, right = width - 14, top = 15, bottom = height - 30;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  ctx.font = "12px system-ui, sans-serif";
  const x = i => left + i / (bins.length - 1) * (right - left);
  const y = value => top + (1 - value) * (bottom - top) / 2;
  for (const tick of [-1, 0, 1]) {
    ctx.fillStyle = themeColor("--chart-text", "#344c52");
    ctx.fillText(String(tick), 6, y(tick) + 4);
    ctx.strokeStyle = themeColor("--chart-grid", "#c5d2d0");
    ctx.beginPath();
    ctx.moveTo(left, y(tick));
    ctx.lineTo(right, y(tick));
    ctx.stroke();
  }
  ctx.fillText(format(bins[0].frequency_hz) + " Hz", left, bottom + 20);
  ctx.textAlign = "right";
  ctx.fillText(format(bins.at(-1).frequency_hz) + " Hz", right, bottom + 20);
  if (control) {
    ctx.fillStyle = themeColor("--warning-soft", "#efd58a");
    ctx.fillRect(x(Number(control.value)) - 2, top, 4, bottom - top);
  }
  for (const [key, color, dash] of [["co_coherence", themeColor("--series-1", "#006b64"), []], ["quadrature_coherence", themeColor("--series-2", "#754b91"), [5, 3]]]) {
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 2;
    ctx.setLineDash(dash);
    ctx.beginPath();
    let connected = false;
    bins.forEach((bin, i) => {
      if (bin[key] == null) {
        connected = false;
      } else {
        if (connected) ctx.lineTo(x(i), y(bin[key]));
        else ctx.moveTo(x(i), y(bin[key]));
        if (!connected && bins[i+1]?.[key] == null) ctx.fillRect(x(i)-1.5, y(bin[key])-1.5, 3, 3);
        connected = true;
      }
    });
    ctx.stroke();
  }
}

function inspectBin() {
  const bin = bins[Number(control.value)];
  control.setAttribute("aria-valuetext", format(bin.frequency_hz) + " Hz");
  reading.textContent = format(bin.frequency_hz) + " Hz · Co-coherence " + coefficient(bin.co_coherence) +
    " · Quadrature " + coefficient(bin.quadrature_coherence) + " · Magnitude squared " + format(bin.magnitude_squared_coherence) +
    " · Phase " + (bin.phase_deg == null ? "unresolved" : format(bin.phase_deg) + "°");
  drawSpectrum();
}

function enableDownload(id, text, type) {
  const link = document.getElementById(id);
  link.href = URL.createObjectURL(new Blob([text], {type}));
  link.hidden = false;
}

const columns = Object.keys(bins[0]);
const csv = [columns.join(","), ...bins.map(bin => columns.map(key => bin[key] ?? "").join(","))].join("\r\n") + "\r\n";
enableDownload("coherence-json", JSON.stringify(analysis, null, 2), "application/json");
enableDownload("coherence-csv", csv, "text/csv;charset=utf-8");

if (control) {
  control.addEventListener("input", inspectBin);
  inspectBin();
}
new ResizeObserver(drawSpectrum).observe(canvas);
if (window.WindformaTheme) window.WindformaTheme.onChange(drawSpectrum);
