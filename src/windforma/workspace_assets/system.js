(function () {
  const target = document.querySelector("[data-gpu-renderer]");
  if (!target) return;
  const canvas = document.createElement("canvas");
  const gl = canvas.getContext("webgl2");
  if (!gl) {
    target.textContent = "WebGL 2 is unavailable in this browser, so 3D views are disabled.";
    return;
  }
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  const renderer = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
  target.textContent = `${renderer} · WebGL 2`;
})();
