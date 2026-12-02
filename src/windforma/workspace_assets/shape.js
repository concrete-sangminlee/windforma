const panel = document.querySelector("[data-shape-url]");
const canvas = panel.querySelector("canvas");
const context = canvas.getContext("2d");
const status = panel.querySelector("[data-shape-status]");
const views = {
  iso: [-0.6, 0.48, "입체"],
  top: [0, Math.PI / 2, "평면"],
  south: [0, 0, "남측"],
  east: [-Math.PI / 2, 0, "동측"],
};
let triangles;
let selected = "iso";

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
  fetch(panel.dataset.shapeUrl).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "형상을 읽을 수 없습니다.");
    triangles = data.triangles;
    const current = triangles.length.toLocaleString("ko-KR");
    const total = data.model_triangles.toLocaleString("ko-KR");
    status.textContent = triangles.length === data.model_triangles ? `삼각형 ${total}개` : `${total}개 중 ${current}개 표시`;
    drawShape();
  }).catch(error => { status.textContent = `미리 보기를 표시할 수 없습니다. ${error.message}`; });
} else {
  status.textContent = "브라우저에서 형상을 그릴 수 없습니다.";
}
