const panel = document.querySelector("[data-shape-url]");
const canvas = panel.querySelector("canvas");
const context = canvas.getContext("2d");
const status = panel.querySelector("[data-shape-status]");
const windCaption = panel.querySelector("[data-wind-caption]");
const pressurePanel = panel.querySelector("[data-shape-pressure]");
const pressureToggle = panel.querySelector("[data-pressure-layer]");
const pressureLegend = panel.querySelector("[data-pressure-legend]");
const pressureScale = panel.querySelector("[data-pressure-scale]");
const pressureLow = panel.querySelector("[data-pressure-low]");
const pressureHigh = panel.querySelector("[data-pressure-high]");
const pressureSurface = panel.querySelector("[data-pressure-surface]");
const pressureSurfaceControl = panel.querySelector("[data-pressure-surface-control]");
const contextPanel = panel.querySelector("[data-shape-surroundings]");
const contextToggle = panel.querySelector("[data-context-layer]");
const views = {
  iso: [-0.6, 0.48, "Isometric"],
  top: [0, Math.PI / 2, "Plan"],
  south: [0, 0, "South"],
  east: [-Math.PI / 2, 0, "East"],
};
let triangles;
let wind;
let pressure;
let surroundings;
let contextPressure;
let pressureBound = 1;
let pressureRequest;
let pressureNotice;
let selected = "iso";

function selectedPressure() { return pressureSurface.value === "context" ? contextPressure : pressure; }

function updatePressureLegend() {
  const active = selectedPressure();
  if (!active) {
    pressureLegend.textContent = pressureNotice || "";
    return;
  }
  const [minimum, maximum] = active.cp_range.map(value => value.toFixed(3));
  const count = active.sample_count.toLocaleString("en-US");
  const kept = active.samples.length < active.sample_count ? ` (${active.samples.length.toLocaleString("en-US")} shown)` : "";
  const scale = pressure && contextPressure ? " · Shared scale" : "";
  pressureLegend.textContent = `Cp ${minimum} to ${maximum} · ${count} face centres${kept}${scale}`;
  if (pressureNotice) pressureLegend.textContent += ` · ${pressureNotice}`;
}

function pressureColor(cp) {
  const neutral = [239, 236, 226];
  const pole = cp < 0 ? [17, 76, 155] : [164, 46, 27];
  const fraction = Math.min(Math.abs(cp) / pressureBound, 1);
  return `rgb(${neutral.map((value, i) => Math.round(value + (pole[i] - value) * fraction)).join(",")})`;
}

function loadPressure() {
  if (pressureRequest) return;
  pressureNotice = "Loading pressure samples";
  updatePressureLegend();
  const url = new URL(panel.dataset.shapeUrl, location.origin);
  url.searchParams.set("layer", "pressure");
  pressureRequest = fetch(url).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load pressure samples.");
    pressure = data.pressure;
    contextPressure = surroundings ? data.context_pressure : undefined;
    if (!pressure && !contextPressure) {
      throw new Error(data.pressure_error || data.context_pressure_error || "No pressure samples are available.");
    }
    pressureNotice = [data.pressure_error, data.context_pressure_error].filter(Boolean).join(" · ");
    pressureBound = Math.max(...(pressure?.cp_range || []).map(Math.abs), ...(contextPressure?.cp_range || []).map(Math.abs), 1e-8);
    const limit = pressureBound < .001 || pressureBound >= 1e4 ? pressureBound.toExponential(2) : pressureBound.toFixed(3);
    pressureLow.textContent = `−${limit}`;
    pressureHigh.textContent = `+${limit}`;
    pressureSurface.value = pressure ? "target" : "context";
    refreshPressure();
  }).catch(error => {
    pressureRequest = undefined;
    pressureNotice = `${error.message} Toggle Surface Cp samples to retry.`;
    updatePressureLegend();
  });
}

function refreshPressure() {
  pressureSurfaceControl.hidden = !(pressureToggle.checked && pressure && contextPressure);
  pressureLegend.hidden = !pressureToggle.checked;
  pressureScale.hidden = !(pressureToggle.checked && selectedPressure());
  if (pressureToggle.checked && pressureSurface.value === "context") contextToggle.checked = true;
  updatePressureLegend();
  drawShape();
}

function drawArrow(origin, vector, length, text, color, ratio) {
  const magnitude = Math.hypot(vector[0], vector[1]);
  if (magnitude < 0.04) return;
  const dx = vector[0] / magnitude;
  const dy = -vector[1] / magnitude;
  const head = [origin[0] + dx * length, origin[1] + dy * length];
  const tip = 6 * ratio;
  context.strokeStyle = color;
  context.fillStyle = color;
  context.lineWidth = 2 * ratio;
  context.beginPath();
  context.moveTo(...origin);
  context.lineTo(...head);
  context.lineTo(head[0] - (dx - dy) * tip, head[1] - (dy + dx) * tip);
  context.moveTo(...head);
  context.lineTo(head[0] - (dx + dy) * tip, head[1] - (dy - dx) * tip);
  context.stroke();
  context.font = `700 ${11 * ratio}px system-ui`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillText(text, head[0] + dx * 9 * ratio, head[1] + dy * 9 * ratio);
}

function drawShape() {
  if (!context || !triangles) return;
  const size = canvas.getBoundingClientRect();
  const ratio = Math.min(devicePixelRatio, 2);
  const width = Math.round(size.width * ratio);
  const height = Math.round(size.height * ratio);
  if (!width || !height) return;
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }

  const [yaw, pitch] = views[selected];
  const cy = Math.cos(yaw);
  const sy = Math.sin(yaw);
  const cp = Math.cos(pitch);
  const sp = Math.sin(pitch);
  const project = ([x, y, z]) => {
    const depth = x * sy + y * cy;
    return [x * cy - y * sy, z * cp + depth * sp, z * sp - depth * cp];
  };
  const projected = triangles.map(face => ({ points: face.map(project), primary: true }));
  if (surroundings && contextToggle.checked) {
    for (const face of surroundings.triangles) projected.push({ points: face.map(project), primary: false });
  }
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const face of projected) {
    for (const [x, y] of face.points) {
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x);
      maxY = Math.max(maxY, y);
    }
  }
  const span = Math.max(maxX - minX, maxY - minY);
  if (!span) return;
  const scale = 0.78 * Math.min(width / (maxX - minX), height / (maxY - minY));
  const plotX = (x) => width / 2 + (x - (minX + maxX) / 2) * scale;
  const plotY = (y) => height / 2 - (y - (minY + maxY) / 2) * scale;
  const depth = (face) => face[0][2] + face[1][2] + face[2][2];
  projected.sort((a, b) => depth(a.points) - depth(b.points));
  context.clearRect(0, 0, width, height);
  context.strokeStyle = "rgba(8, 64, 56, .48)";
  context.lineWidth = Math.max(ratio * 0.55, 1);
  for (const { points: face, primary } of projected) {
    const [a, b, c] = face;
    const winding = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    if (Math.abs(winding) < 1e-9) continue;
    const value = Math.min(69, Math.max(34, 48 + depth(face) * 13));
    context.fillStyle = primary ? `hsl(166 34% ${value}%)` : `hsl(207 12% ${Math.min(83, value + 22)}%)`;
    context.strokeStyle = primary ? "rgba(8, 64, 56, .48)" : "rgba(59, 71, 79, .48)";
    context.beginPath();
    context.moveTo(plotX(a[0]), plotY(a[1]));
    context.lineTo(plotX(b[0]), plotY(b[1]));
    context.lineTo(plotX(c[0]), plotY(c[1]));
    context.closePath();
    context.fill();
    context.stroke();
  }
  const activePressure = selectedPressure();
  if (activePressure && pressureToggle.checked) {
    const visible = [];
    for (const [x, y, z, nx, ny, nz, cp] of activePressure.samples) {
      if (project([nx, ny, nz])[2] < -0.05) visible.push([project([x, y, z]), cp]);
    }
    visible.sort((a, b) => a[0][2] - b[0][2]);
    for (const [[x, y], cp] of visible) {
      context.fillStyle = pressureColor(cp);
      context.strokeStyle = "#fff";
      context.lineWidth = ratio;
      context.beginPath();
      context.arc(plotX(x), plotY(y), 3.6 * ratio, 0, Math.PI * 2);
      context.fill();
      context.stroke();
    }
  }
  drawArrow([38 * ratio, height - 36 * ratio], project([0, 1, 0]), 17 * ratio, "N", "#39545d", ratio);
  if (wind) {
    drawArrow([width - 40 * ratio, height - 36 * ratio], project([...wind, 0]),
      21 * ratio, "", "#9b4718", ratio);
  }
}

for (const button of panel.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    panel.querySelector('[aria-pressed="true"]').setAttribute("aria-pressed", "false");
    selected = button.dataset.view;
    button.setAttribute("aria-pressed", "true");
    canvas.setAttribute("aria-label", `${views[selected][2]} view of the STL building`);
    drawShape();
  });
}

if (context) {
  new ResizeObserver(drawShape).observe(canvas);
  pressureToggle.addEventListener("change", () => {
    if (pressureToggle.checked) loadPressure();
    refreshPressure();
  });
  contextToggle.addEventListener("change", () => {
    if (!contextToggle.checked && pressureSurface.value === "context") {
      if (pressure) pressureSurface.value = "target";
      else pressureToggle.checked = false;
    }
    refreshPressure();
  });
  pressureSurface.addEventListener("change", () => {
    if (pressureSurface.value === "context") contextToggle.checked = true;
    refreshPressure();
  });
  fetch(panel.dataset.shapeUrl).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load geometry.");
    triangles = data.triangles;
    surroundings = data.surroundings;
    if (surroundings) contextPanel.hidden = false;
    wind = data.wind_towards_xy;
    pressurePanel.hidden = !data.pressure_available;
    if (wind) {
      const heading = data.wind_from_deg.toLocaleString("en-US", { maximumFractionDigits: 2 });
      windCaption.textContent = `Wind from ${heading}° · Orange arrow shows the flow direction`;
      windCaption.hidden = false;
    }
    const current = triangles.length.toLocaleString("en-US");
    const total = data.model_triangles.toLocaleString("en-US");
    const shapeText = triangles.length === data.model_triangles ? `${total} triangles` : `${current} of ${total} triangles shown`;
    status.textContent = [shapeText, data.context_error].filter(Boolean).join(" · ");
    if (data.pressure_available && pressureToggle.checked) loadPressure();
    drawShape();
  }).catch(error => { status.textContent = `Unable to display the preview. ${error.message}`; });
} else {
  status.textContent = "The browser cannot draw the geometry preview.";
}
