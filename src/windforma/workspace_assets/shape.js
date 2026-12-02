const panel = document.querySelector("[data-shape-url]");
const canvas = panel.querySelector("canvas");
const context = canvas.getContext("2d");
const status = panel.querySelector("[data-shape-status]");
const windCaption = panel.querySelector("[data-wind-caption]");
const pressurePanel = panel.querySelector("[data-shape-pressure]");
const pressureToggle = panel.querySelector("[data-pressure-layer]");
const pressureLegend = panel.querySelector("[data-pressure-legend]");
const views = {
  iso: [-0.6, 0.48, "입체"],
  top: [0, Math.PI / 2, "평면"],
  south: [0, 0, "남측"],
  east: [-Math.PI / 2, 0, "동측"],
};
let triangles;
let wind;
let pressure;
let selected = "iso";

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
  const projected = triangles.map(face => face.map(project));
  let extent = 0;
  for (const face of projected) {
    for (const [x, y] of face) extent = Math.max(extent, Math.abs(x), Math.abs(y));
  }
  if (!extent) return;
  const scale = Math.min(width, height) * 0.4 / extent;
  const depth = (face) => face[0][2] + face[1][2] + face[2][2];
  projected.sort((a, b) => depth(a) - depth(b));
  context.clearRect(0, 0, width, height);
  context.strokeStyle = "rgba(8, 64, 56, .48)";
  context.lineWidth = Math.max(ratio * 0.55, 1);
  for (const face of projected) {
    const [a, b, c] = face;
    const winding = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    if (Math.abs(winding) < 1e-9) continue;
    const value = Math.min(69, Math.max(34, 48 + depth(face) * 13));
    context.fillStyle = `hsl(166 34% ${value}%)`;
    context.beginPath();
    context.moveTo(width / 2 + a[0] * scale, height / 2 - a[1] * scale);
    context.lineTo(width / 2 + b[0] * scale, height / 2 - b[1] * scale);
    context.lineTo(width / 2 + c[0] * scale, height / 2 - c[1] * scale);
    context.closePath();
    context.fill();
    context.stroke();
  }
  if (pressure && pressureToggle.checked) {
    const bound = Math.max(...pressure.cp_range.map(Math.abs), 1e-8);
    const visible = [];
    for (const [x, y, z, nx, ny, nz, cp] of pressure.samples) {
      if (project([nx, ny, nz])[2] < -0.05) visible.push([project([x, y, z]), cp]);
    }
    visible.sort((a, b) => a[0][2] - b[0][2]);
    for (const [[x, y], cp] of visible) {
      const shade = Math.min(Math.abs(cp) / bound, 1);
      context.fillStyle = `hsl(${cp < 0 ? 215 : 18} ${40 + shade * 47}% ${86 - shade * 48}%)`;
      context.strokeStyle = "#fff";
      context.lineWidth = ratio;
      context.beginPath();
      context.arc(width / 2 + x * scale, height / 2 - y * scale, 3.6 * ratio, 0, Math.PI * 2);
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
    canvas.setAttribute("aria-label", `STL 건물의 ${views[selected][2]} 보기`);
    drawShape();
  });
}

if (context) {
  new ResizeObserver(drawShape).observe(canvas);
  pressureToggle.addEventListener("change", drawShape);
  fetch(panel.dataset.shapeUrl).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "형상을 읽을 수 없습니다.");
    triangles = data.triangles;
    wind = data.wind_towards_xy;
    pressure = data.pressure;
    if (pressure) {
      const [minimum, maximum] = pressure.cp_range.map(value => value.toFixed(3));
      const count = pressure.sample_count.toLocaleString("ko-KR");
      const kept = pressure.samples.length < pressure.sample_count ? ` 중 ${pressure.samples.length.toLocaleString("ko-KR")}개 사용` : "";
      pressureLegend.textContent = `Cp ${minimum} ~ ${maximum} · 면 중심 ${count}개${kept} · 파란색 흡입, 붉은색 양압`;
      pressurePanel.hidden = false;
    }
    if (wind) {
      const heading = data.wind_from_deg.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
      windCaption.textContent = `불어오는 방향 ${heading}° · 주황색 화살표는 바람의 이동 방향`;
      windCaption.hidden = false;
    }
    const current = triangles.length.toLocaleString("ko-KR");
    const total = data.model_triangles.toLocaleString("ko-KR");
    const shapeText = triangles.length === data.model_triangles ? `삼각형 ${total}개` : `${total}개 중 ${current}개 표시`;
    status.textContent = data.pressure_error ? `${shapeText} · ${data.pressure_error}` : shapeText;
    drawShape();
  }).catch(error => { status.textContent = `미리 보기를 표시할 수 없습니다. ${error.message}`; });
} else {
  status.textContent = "브라우저에서 형상을 그릴 수 없습니다.";
}
