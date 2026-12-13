(() => {
  "use strict";

  const RAD = Math.PI / 180;
  const FOV = 30 * RAD;
  const PRESETS = {
    iso: { azimuth: -52, elevation: 24, projection: "perspective" },
    top: { azimuth: -90, elevation: 90, projection: "orthographic" },
    south: { azimuth: -90, elevation: 0, projection: "orthographic" },
    north: { azimuth: 90, elevation: 0, projection: "orthographic" },
    east: { azimuth: 0, elevation: 0, projection: "orthographic" },
    west: { azimuth: 180, elevation: 0, projection: "orthographic" },
  };

  const MESH_VERTEX = `#version 300 es
  in vec3 aPosition; in vec3 aNormal; in float aValue;
  uniform mat4 uViewProjection; uniform mat4 uView;
  out vec3 vNormal; out float vValue;
  void main() {
    vNormal = mat3(uView) * aNormal;
    vValue = aValue;
    gl_Position = uViewProjection * vec4(aPosition, 1.0);
  }`;
  const MESH_FRAGMENT = `#version 300 es
  precision highp float;
  in vec3 vNormal; in float vValue;
  uniform sampler2D uLut; uniform vec2 uRange; uniform float uUseLut;
  uniform vec4 uColor; uniform vec3 uMissing; uniform float uShade;
  out vec4 outColor;
  void main() {
    vec3 n = normalize(vNormal);
    if (!gl_FrontFacing) n = -n;
    float light = 0.58 + 0.42 * max(dot(n, normalize(vec3(0.32, 0.48, 0.82))), 0.0);
    vec3 base = uColor.rgb;
    if (uUseLut > 0.5) {
      float t = clamp((vValue - uRange.x) / max(uRange.y - uRange.x, 1e-20), 0.0, 1.0);
      base = vValue < -1e29 ? uMissing : texture(uLut, vec2(t, 0.5)).rgb;
    }
    outColor = vec4(base * mix(1.0, light, uShade), uColor.a);
  }`;
  const LINE_VERTEX = `#version 300 es
  in vec2 aCorner; in vec3 aStart; in vec3 aEnd; in vec4 aColor;
  uniform mat4 uViewProjection; uniform vec2 uViewport; uniform float uWidth;
  out vec4 vColor;
  void main() {
    vec4 a = uViewProjection * vec4(aStart, 1.0);
    vec4 b = uViewProjection * vec4(aEnd, 1.0);
    float limit = 1e-4;
    vColor = aColor;
    if (a.w < limit && b.w < limit) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    if (a.w < limit) a = mix(a, b, (limit - a.w) / (b.w - a.w));
    if (b.w < limit) b = mix(b, a, (limit - b.w) / (a.w - b.w));
    vec2 sa = a.xy / a.w * uViewport;
    vec2 sb = b.xy / b.w * uViewport;
    vec2 along = sb - sa;
    float len = length(along);
    vec2 dir = len > 1e-6 ? along / len : vec2(1.0, 0.0);
    vec4 p = mix(a, b, aCorner.x);
    p.xy += vec2(-dir.y, dir.x) * aCorner.y * uWidth / uViewport * p.w;
    gl_Position = p;
  }`;
  const LINE_FRAGMENT = `#version 300 es
  precision highp float;
  in vec4 vColor; out vec4 outColor;
  void main() { outColor = vColor; }`;
  const POINT_VERTEX = `#version 300 es
  in vec2 aCorner; in vec3 aCenter; in vec4 aColor;
  uniform mat4 uViewProjection; uniform vec2 uViewport; uniform float uSize;
  out vec4 vColor; out vec2 vCorner;
  void main() {
    vec4 p = uViewProjection * vec4(aCenter, 1.0);
    p.xy += aCorner * uSize / uViewport * p.w;
    vColor = aColor; vCorner = aCorner;
    gl_Position = p;
  }`;
  const POINT_FRAGMENT = `#version 300 es
  precision highp float;
  in vec4 vColor; in vec2 vCorner;
  uniform vec4 uRing; uniform float uSize;
  out vec4 outColor;
  void main() {
    float r = length(vCorner);
    if (r > 1.0) discard;
    float edge = 1.0 - 4.0 / max(uSize, 8.0);
    outColor = r > edge ? uRing : vColor;
  }`;
  const GRID_VERTEX = `#version 300 es
  in vec2 aCorner;
  uniform mat4 uViewProjection; uniform vec3 uCenter; uniform float uRadius;
  out vec2 vPlane;
  void main() {
    vPlane = uCenter.xy + aCorner * uRadius;
    gl_Position = uViewProjection * vec4(vPlane, uCenter.z, 1.0);
  }`;
  const GRID_FRAGMENT = `#version 300 es
  precision highp float;
  in vec2 vPlane;
  uniform vec3 uCenter; uniform float uRadius; uniform float uCell;
  uniform vec4 uMinor; uniform vec4 uMajor;
  out vec4 outColor;
  float lines(vec2 p, float cell) {
    vec2 q = p / cell;
    vec2 w = max(fwidth(q), vec2(1e-6));
    vec2 g = abs(fract(q - 0.5) - 0.5) / w;
    float density = 1.0 - smoothstep(0.12, 0.45, max(w.x, w.y));
    return (1.0 - min(min(g.x, g.y) / 0.75, 1.0)) * density;
  }
  void main() {
    float fade = 1.0 - smoothstep(0.18, 0.95, length(vPlane - uCenter.xy) / uRadius);
    float minor = lines(vPlane, uCell) * uMinor.a * 0.45;
    float major = lines(vPlane, uCell * 5.0) * uMajor.a * 0.8;
    float alpha = max(minor, major) * fade;
    if (alpha < 0.004) discard;
    outColor = vec4(mix(uMinor.rgb, uMajor.rgb, step(minor, major)), alpha);
  }`;

  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function add(a, b, s = 1) { return [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s]; }
  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
      out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
    }
    return out;
  }
  function transform(m, p) {
    return [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
      m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14], m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15]];
  }
  function parseColor(text, fallback) {
    const value = (text || "").trim();
    const hex = /^#([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(value);
    if (hex) {
      const n = parseInt(hex[1], 16);
      return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255, hex[2] ? parseInt(hex[2], 16) / 255 : 1];
    }
    const short = /^#([0-9a-f]{3})$/i.exec(value);
    if (short) return short[1].split("").map(c => parseInt(c + c, 16) / 255).concat(1);
    const rgb = /^rgba?\(([^)]+)\)$/i.exec(value);
    if (rgb) {
      const parts = rgb[1].split(/[\s,/]+/).filter(Boolean).map(Number);
      if (parts.length >= 3 && parts.every(Number.isFinite)) return [parts[0] / 255, parts[1] / 255, parts[2] / 255, parts[3] ?? 1];
    }
    return fallback;
  }
  function rampColor(stops, t) {
    const scaled = Math.min(Math.max(t, 0), 1) * (stops.length - 1);
    const index = Math.min(Math.floor(scaled), stops.length - 2);
    const f = scaled - index;
    return stops[index].map((v, i) => v + (stops[index + 1][i] - v) * f);
  }
  function lutPixels(stops, bands) {
    const pixels = new Uint8Array(256 * 4);
    for (let i = 0; i < 256; i++) {
      let t = i / 255;
      if (bands) t = (Math.min(Math.floor(t * bands), bands - 1) + 0.5) / bands;
      const color = rampColor(stops, t);
      pixels.set([color[0] * 255, color[1] * 255, color[2] * 255, 255], i * 4);
    }
    return pixels;
  }
  function flatNormals(positions) {
    const normals = new Float32Array(positions.length);
    for (let i = 0; i < positions.length; i += 9) {
      const a = [positions[i], positions[i + 1], positions[i + 2]];
      const n = cross(sub([positions[i + 3], positions[i + 4], positions[i + 5]], a),
        sub([positions[i + 6], positions[i + 7], positions[i + 8]], a));
      const length = Math.hypot(n[0], n[1], n[2]) || 1;
      for (let k = 0; k < 9; k += 3) normals.set([n[0] / length, n[1] / length, n[2] / length], i + k);
    }
    return normals;
  }

  function create(host, options = {}) {
    const canvas = document.createElement("canvas");
    canvas.className = "viewport-canvas";
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", options.label || "Interactive 3D view. Drag to orbit, scroll to zoom, right-drag to pan.");
    const overlay = document.createElement("div");
    overlay.className = "viewport-labels";
    const triad = document.createElement("canvas");
    triad.className = "viewport-triad";
    triad.setAttribute("aria-hidden", "true");
    const sheet = document.createElement("canvas");
    sheet.className = "viewport-print";
    sheet.setAttribute("aria-hidden", "true");
    sheet.width = sheet.height = 0;
    host.append(canvas, sheet, overlay, triad);

    const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: false, powerPreference: "high-performance" });
    if (!gl) {
      canvas.remove();
      triad.remove();
      sheet.remove();
      const note = document.createElement("p");
      note.className = "viewport-fallback";
      note.textContent = "The 3D view needs WebGL 2. Enable hardware acceleration or use a current browser. Tables and exports remain available.";
      host.append(note);
      return null;
    }

    const objects = new Map();
    const labels = new Map();
    const camera = { azimuth: PRESETS.iso.azimuth, elevation: PRESETS.iso.elevation, distance: 10, target: [0, 0, 0], projection: "perspective" };
    const state = { bounds: null, radius: 1, dirty: true, frame: 0, animation: null, theme: {}, luts: {}, bands: 0,
      grid: true, viewProjection: new Float32Array(16), view: new Float32Array(16), width: 1, height: 1, ratio: 1 };
    let programs;
    let quad;
    let lost = false;
    let home = PRESETS.iso;

    function shader(type, source) {
      const item = gl.createShader(type);
      gl.shaderSource(item, source);
      gl.compileShader(item);
      if (!gl.getShaderParameter(item, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(item));
      return item;
    }
    function program(vertex, fragment) {
      const item = gl.createProgram();
      gl.attachShader(item, shader(gl.VERTEX_SHADER, vertex));
      gl.attachShader(item, shader(gl.FRAGMENT_SHADER, fragment));
      gl.linkProgram(item);
      if (!gl.getProgramParameter(item, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(item));
      const uniforms = {};
      const attributes = {};
      for (let i = 0; i < gl.getProgramParameter(item, gl.ACTIVE_UNIFORMS); i++) {
        const name = gl.getActiveUniform(item, i).name;
        uniforms[name] = gl.getUniformLocation(item, name);
      }
      for (let i = 0; i < gl.getProgramParameter(item, gl.ACTIVE_ATTRIBUTES); i++) {
        const name = gl.getActiveAttrib(item, i).name;
        attributes[name] = gl.getAttribLocation(item, name);
      }
      return { item, uniforms, attributes };
    }
    function buffer(data, usage = gl.STATIC_DRAW) {
      const item = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, item);
      gl.bufferData(gl.ARRAY_BUFFER, data, usage);
      return item;
    }
    function attribute(location, item, size, stride = 0, offset = 0, divisor = 0) {
      if (location === undefined || location < 0) return;
      gl.bindBuffer(gl.ARRAY_BUFFER, item);
      gl.enableVertexAttribArray(location);
      gl.vertexAttribPointer(location, size, gl.FLOAT, false, stride, offset);
      gl.vertexAttribDivisor(location, divisor);
    }

    function readTheme() {
      const style = getComputedStyle(host);
      const color = (name, fallback) => parseColor(style.getPropertyValue(name), fallback);
      const ramp = name => style.getPropertyValue(name).split(",").map(part => parseColor(part, null)).filter(Boolean);
      state.theme = {
        minor: color("--viewport-grid", [0.5, 0.55, 0.6, 0.25]), major: color("--viewport-grid-strong", [0.5, 0.55, 0.6, 0.5]),
        ring: color("--viewport-surface", [1, 1, 1, 1]), missing: color("--viewport-missing", [0.6, 0.62, 0.65, 1]),
        ink: color("--viewport-ink", [0.1, 0.12, 0.15, 1]),
        ramps: { diverging: ramp("--ramp-diverging"), sequential: ramp("--ramp-sequential") },
      };
      buildLuts();
    }
    function buildLuts() {
      for (const [name, stops] of Object.entries(state.theme.ramps)) {
        if (stops.length < 2) continue;
        const texture = state.luts[name] || gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, lutPixels(stops, state.bands));
        const filter = state.bands ? gl.NEAREST : gl.LINEAR;
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        state.luts[name] = texture;
      }
    }

    function upload(object) {
      const data = object.data;
      object.vao = gl.createVertexArray();
      gl.bindVertexArray(object.vao);
      if (object.kind === "mesh") {
        const p = programs.mesh.attributes;
        object.count = data.positions.length / 3;
        object.buffers = { positions: buffer(data.positions), normals: buffer(data.normals), values: buffer(data.values) };
        attribute(p.aPosition, object.buffers.positions, 3);
        attribute(p.aNormal, object.buffers.normals, 3);
        attribute(p.aValue, object.buffers.values, 1);
      } else if (object.kind === "lines") {
        const p = programs.line.attributes;
        object.count = data.segments.length / 6;
        object.buffers = { segments: buffer(data.segments, gl.DYNAMIC_DRAW), colors: buffer(data.colors, gl.DYNAMIC_DRAW) };
        attribute(p.aCorner, quad.line, 2);
        attribute(p.aStart, object.buffers.segments, 3, 24, 0, 1);
        attribute(p.aEnd, object.buffers.segments, 3, 24, 12, 1);
        attribute(p.aColor, object.buffers.colors, 4, 0, 0, 1);
      } else {
        const p = programs.point.attributes;
        object.count = data.centers.length / 3;
        object.buffers = { centers: buffer(data.centers, gl.DYNAMIC_DRAW), colors: buffer(data.colors, gl.DYNAMIC_DRAW) };
        attribute(p.aCorner, quad.point, 2);
        attribute(p.aCenter, object.buffers.centers, 3, 0, 0, 1);
        attribute(p.aColor, object.buffers.colors, 4, 0, 0, 1);
      }
      gl.bindVertexArray(null);
    }
    function release(object) {
      if (!object.buffers) return;
      for (const item of Object.values(object.buffers)) gl.deleteBuffer(item);
      gl.deleteVertexArray(object.vao);
      object.buffers = object.vao = null;
    }
    function setup() {
      programs = { mesh: program(MESH_VERTEX, MESH_FRAGMENT), line: program(LINE_VERTEX, LINE_FRAGMENT),
        point: program(POINT_VERTEX, POINT_FRAGMENT), grid: program(GRID_VERTEX, GRID_FRAGMENT) };
      quad = { line: buffer(new Float32Array([0, -1, 1, -1, 0, 1, 1, 1])), point: buffer(new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1])) };
      quad.gridVao = gl.createVertexArray();
      gl.bindVertexArray(quad.gridVao);
      attribute(programs.grid.attributes.aCorner, quad.point, 2);
      gl.bindVertexArray(null);
      state.luts = {};
      readTheme();
      for (const object of objects.values()) upload(object);
    }

    function colorsFor(count, color, perItem) {
      if (perItem && perItem.length === count * 4) return perItem;
      const colors = new Float32Array(count * 4);
      for (let i = 0; i < count; i++) colors.set(color, i * 4);
      return colors;
    }
    function put(id, object) {
      const previous = objects.get(id);
      if (previous) release(previous);
      objects.set(id, object);
      if (!lost) upload(object);
      measure();
      invalidate();
    }
    function addMesh(id, spec) {
      const positions = spec.positions instanceof Float32Array ? spec.positions : new Float32Array(spec.positions);
      const count = positions.length / 3;
      const values = spec.values ? (spec.values instanceof Float32Array ? spec.values : new Float32Array(spec.values)) : new Float32Array(count);
      put(id, { kind: "mesh", visible: spec.visible !== false, pickable: !!spec.pickable, faceIds: spec.faceIds || null,
        ramp: spec.ramp || null, range: spec.range || [0, 1], color: spec.color || [0.7, 0.72, 0.75, 1], shade: spec.shade ?? 1,
        bounded: spec.bounded !== false, data: { positions, normals: spec.normals || flatNormals(positions), values } });
    }
    function addLines(id, spec) {
      const segments = spec.segments instanceof Float32Array ? spec.segments : new Float32Array(spec.segments);
      const color = spec.color || [0, 0, 0, 1];
      put(id, { kind: "lines", visible: spec.visible !== false, width: spec.width || 1.5, color, overlay: !!spec.overlay,
        bounded: spec.bounded !== false, data: { segments, colors: colorsFor(segments.length / 6, color, spec.colors) } });
    }
    function addPoints(id, spec) {
      const centers = spec.centers instanceof Float32Array ? spec.centers : new Float32Array(spec.centers);
      const color = spec.color || [0, 0, 0, 1];
      put(id, { kind: "points", visible: spec.visible !== false, size: spec.size || 9, color, overlay: spec.overlay !== false,
        bounded: spec.bounded !== false, data: { centers, colors: colorsFor(centers.length / 3, color, spec.colors) } });
    }
    function update(id, changes) {
      const object = objects.get(id);
      if (!object) return;
      for (const key of ["visible", "range", "color", "ramp", "shade", "width", "size"]) if (key in changes) object[key] = changes[key];
      const rewrite = (name, key, value) => {
        const data = value instanceof Float32Array ? value : new Float32Array(value);
        const resized = data.length !== object.data[key].length;
        object.data[key] = data;
        if (lost) return;
        gl.bindBuffer(gl.ARRAY_BUFFER, object.buffers[name]);
        if (resized) gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        else gl.bufferSubData(gl.ARRAY_BUFFER, 0, data);
      };
      if (changes.values && object.kind === "mesh") rewrite("values", "values", changes.values);
      if (changes.segments && object.kind === "lines") {
        rewrite("segments", "segments", changes.segments);
        object.count = object.data.segments.length / 6;
        if (object.data.colors.length !== object.count * 4 && !changes.colors) {
          rewrite("colors", "colors", colorsFor(object.count, object.color));
        }
      }
      if (changes.centers && object.kind === "points") {
        rewrite("centers", "centers", changes.centers);
        object.count = object.data.centers.length / 3;
        if (object.data.colors.length !== object.count * 4 && !changes.colors) {
          rewrite("colors", "colors", colorsFor(object.count, object.color));
        }
      }
      if (changes.colors && object.kind !== "mesh") rewrite("colors", "colors", changes.colors);
      if ("color" in changes && object.kind !== "mesh" && !changes.colors) {
        rewrite("colors", "colors", colorsFor(object.count, object.color));
      }
      invalidate();
    }
    function remove(id) {
      const object = objects.get(id);
      if (!object) return;
      release(object);
      objects.delete(id);
      invalidate();
    }

    function measure() {
      const low = [Infinity, Infinity, Infinity];
      const high = [-Infinity, -Infinity, -Infinity];
      for (const object of objects.values()) {
        if (!object.bounded) continue;
        const data = object.data.positions || object.data.segments || object.data.centers;
        for (let i = 0; i < data.length; i += 3) for (let k = 0; k < 3; k++) {
          const v = data[i + k];
          if (v < low[k]) low[k] = v;
          if (v > high[k]) high[k] = v;
        }
      }
      if (!Number.isFinite(low[0])) return;
      state.bounds = { low, high };
      state.radius = Math.max(Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]) / 2, 1e-6);
    }
    function fitDistance() { return state.radius / Math.sin(FOV / 2) * 1.08; }
    function fit(animate = false) {
      if (!state.bounds) return;
      const { low, high } = state.bounds;
      const goal = { target: [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2], distance: fitDistance() };
      if (animate) animateTo(goal);
      else Object.assign(camera, goal);
      invalidate();
    }

    function basis() {
      const az = camera.azimuth * RAD;
      const el = camera.elevation * RAD;
      const dir = [Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)];
      const right = [-Math.sin(az), Math.cos(az), 0];
      return { dir, right, up: cross(right, [-dir[0], -dir[1], -dir[2]]) };
    }
    function matrices() {
      const { dir, right, up } = basis();
      const eye = add(camera.target, dir, camera.distance);
      const view = new Float32Array([right[0], up[0], dir[0], 0, right[1], up[1], dir[1], 0, right[2], up[2], dir[2], 0,
        -dot(right, eye), -dot(up, eye), -dot(dir, eye), 1]);
      const aspect = state.width / state.height;
      const reach = Math.max(state.radius * 12, camera.distance);
      const near = Math.max(camera.distance - reach, camera.distance * 0.02);
      const far = camera.distance + reach;
      let projection;
      if (camera.projection === "orthographic") {
        const half = camera.distance * Math.tan(FOV / 2);
        const depth = reach * 2;
        projection = new Float32Array([1 / (half * aspect), 0, 0, 0, 0, 1 / half, 0, 0, 0, 0, -1 / depth, 0, 0, 0, -camera.distance / depth, 1]);
      } else {
        const f = 1 / Math.tan(FOV / 2);
        projection = new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1,
          0, 0, 2 * far * near / (near - far), 0]);
      }
      state.view = view;
      state.viewProjection = multiply(projection, view);
      state.eye = eye;
    }
    function project(point) {
      const p = transform(state.viewProjection, point);
      if (p[3] <= 0) return null;
      return [(p[0] / p[3] + 1) / 2 * state.width / state.ratio, (1 - p[1] / p[3]) / 2 * state.height / state.ratio, p[2] / p[3]];
    }
    function ray(x, y) {
      const { dir, right, up } = basis();
      const nx = x / (state.width / state.ratio) * 2 - 1;
      const ny = 1 - y / (state.height / state.ratio) * 2;
      const half = Math.tan(FOV / 2);
      const aspect = state.width / state.height;
      if (camera.projection === "orthographic") {
        const origin = add(add(add(camera.target, dir, camera.distance + state.radius * 12), right, nx * half * aspect * camera.distance),
          up, ny * half * camera.distance);
        return { origin, direction: [-dir[0], -dir[1], -dir[2]] };
      }
      const direction = add(add([-dir[0], -dir[1], -dir[2]], right, nx * half * aspect), up, ny * half);
      const length = Math.hypot(direction[0], direction[1], direction[2]);
      return { origin: state.eye, direction: direction.map(v => v / length) };
    }
    function pick(x, y) {
      matrices();
      const { origin, direction } = ray(x, y);
      let best = null;
      for (const [id, object] of objects) {
        if (object.kind !== "mesh" || !object.pickable || !object.visible) continue;
        const p = object.data.positions;
        for (let i = 0; i < p.length; i += 9) {
          const e1 = [p[i + 3] - p[i], p[i + 4] - p[i + 1], p[i + 5] - p[i + 2]];
          const e2 = [p[i + 6] - p[i], p[i + 7] - p[i + 1], p[i + 8] - p[i + 2]];
          const h = cross(direction, e2);
          const a = dot(e1, h);
          if (a > -1e-12 && a < 1e-12) continue;
          const s = [origin[0] - p[i], origin[1] - p[i + 1], origin[2] - p[i + 2]];
          const u = dot(s, h) / a;
          if (u < 0 || u > 1) continue;
          const q = cross(s, e1);
          const v = dot(direction, q) / a;
          if (v < 0 || u + v > 1) continue;
          const t = dot(e2, q) / a;
          if (t > 1e-9 && (!best || t < best.distance)) {
            const triangle = i / 9;
            best = { id, triangle, face: object.faceIds ? object.faceIds[triangle] : triangle, distance: t, point: add(origin, direction, t) };
          }
        }
      }
      return best;
    }

    function resize() {
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(host.clientWidth * ratio));
      const height = Math.max(1, Math.round(host.clientHeight * ratio));
      if (width === state.width && height === state.height && ratio === state.ratio) return;
      Object.assign(state, { width, height, ratio });
      canvas.width = width;
      canvas.height = height;
      invalidate();
    }
    function invalidate() {
      state.dirty = true;
      if (!state.frame) state.frame = requestAnimationFrame(tick);
    }
    function tick(time) {
      state.frame = 0;
      if (state.animation) stepAnimation(time);
      if (options.onFrame && options.onFrame(time)) state.dirty = true;
      if (state.dirty && !lost) draw();
      if (state.animation || (options.isAnimating && options.isAnimating())) invalidate();
    }
    function drawObjects(overlayPass) {
      for (const object of objects.values()) {
        if (!object.visible || !object.count || object.kind === "mesh") continue;
        if (!!object.overlay !== overlayPass) continue;
        const item = object.kind === "lines" ? programs.line : programs.point;
        gl.useProgram(item.item);
        gl.uniformMatrix4fv(item.uniforms.uViewProjection, false, state.viewProjection);
        gl.uniform2f(item.uniforms.uViewport, state.width, state.height);
        gl.bindVertexArray(object.vao);
        if (object.kind === "lines") {
          gl.uniform1f(item.uniforms.uWidth, object.width * state.ratio);
        } else {
          gl.uniform1f(item.uniforms.uSize, object.size * state.ratio);
          gl.uniform4fv(item.uniforms.uRing, state.theme.ring);
        }
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, object.count);
      }
    }
    function draw() {
      state.dirty = false;
      matrices();
      gl.viewport(0, 0, state.width, state.height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.LEQUAL);
      gl.enable(gl.BLEND);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      const mesh = programs.mesh;
      gl.useProgram(mesh.item);
      gl.uniformMatrix4fv(mesh.uniforms.uViewProjection, false, state.viewProjection);
      gl.uniformMatrix4fv(mesh.uniforms.uView, false, state.view);
      gl.uniform3fv(mesh.uniforms.uMissing, state.theme.missing.slice(0, 3));
      gl.uniform1i(mesh.uniforms.uLut, 0);
      gl.activeTexture(gl.TEXTURE0);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1, 1);
      for (const translucent of [false, true]) {
        gl.depthMask(!translucent);
        for (const object of objects.values()) {
          if (object.kind !== "mesh" || !object.visible || (object.color[3] < 1) !== translucent) continue;
          const lut = object.ramp && state.luts[object.ramp];
          gl.uniform1f(mesh.uniforms.uUseLut, lut ? 1 : 0);
          if (lut) gl.bindTexture(gl.TEXTURE_2D, lut);
          gl.uniform2f(mesh.uniforms.uRange, object.range[0], object.range[1]);
          gl.uniform4fv(mesh.uniforms.uColor, object.color);
          gl.uniform1f(mesh.uniforms.uShade, object.shade);
          gl.bindVertexArray(object.vao);
          gl.drawArrays(gl.TRIANGLES, 0, object.count);
        }
        if (!translucent) {
          gl.depthMask(true);
          gl.disable(gl.POLYGON_OFFSET_FILL);
          drawObjects(false);
          if (state.grid && state.bounds) drawGrid();
          gl.enable(gl.POLYGON_OFFSET_FILL);
        }
      }
      gl.disable(gl.POLYGON_OFFSET_FILL);
      gl.depthMask(true);
      gl.disable(gl.DEPTH_TEST);
      drawObjects(true);
      gl.bindVertexArray(null);
      placeLabels();
      drawTriad();
      if (options.onRender) options.onRender();
    }
    function gridCell() {
      const raw = state.radius / 3.2;
      const power = 10 ** Math.floor(Math.log10(raw));
      const scaled = raw / power;
      return (scaled < 2 ? 1 : scaled < 5 ? 2 : 5) * power;
    }
    function drawGrid() {
      const grid = programs.grid;
      gl.useProgram(grid.item);
      gl.depthMask(false);
      gl.uniformMatrix4fv(grid.uniforms.uViewProjection, false, state.viewProjection);
      const { low, high } = state.bounds;
      gl.uniform3f(grid.uniforms.uCenter, (low[0] + high[0]) / 2, (low[1] + high[1]) / 2, Math.min(low[2], 0));
      gl.uniform1f(grid.uniforms.uRadius, state.radius * 6);
      gl.uniform1f(grid.uniforms.uCell, gridCell());
      gl.uniform4fv(grid.uniforms.uMinor, state.theme.minor);
      gl.uniform4fv(grid.uniforms.uMajor, state.theme.major);
      gl.bindVertexArray(quad.gridVao);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.depthMask(true);
    }
    function placeLabels() {
      const placed = [];
      for (const label of labels.values()) {
        const point = label.visible ? project(label.position) : null;
        const shown = !!point && point[2] > -1 && point[2] < 1;
        label.element.hidden = !shown;
        if (!shown) continue;
        if (!label.width) {
          label.width = label.element.offsetWidth;
          label.height = label.element.offsetHeight;
          label.offset = parseFloat(getComputedStyle(label.element).marginTop) || 0;
        }
        const limit = state.width / state.ratio - label.width - 14;
        const x = Math.max(4, Math.min(point[0], limit));
        let top = Math.max(point[1] + label.offset, 4);
        for (let pass = 0; pass < 2; pass++) {
          for (const other of placed) {
            const beside = x < other.x + other.width + 4 && other.x < x + label.width + 4;
            if (beside && top < other.top + other.height + 3 && other.top < top + label.height + 3) top = other.top + other.height + 3;
          }
        }
        placed.push({ x, top, width: label.width, height: label.height });
        label.element.style.transform = `translate(${x.toFixed(1)}px, ${(top - label.offset).toFixed(1)}px)`;
      }
    }
    function drawTriad() {
      const size = 76;
      const ratio = state.ratio;
      if (triad.width !== size * ratio) {
        triad.width = triad.height = size * ratio;
      }
      const context = triad.getContext("2d");
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, size, size);
      const { right, up, dir } = basis();
      const ink = getComputedStyle(host).getPropertyValue("--viewport-ink").trim() || "#1c2530";
      const axes = [["X", [1, 0, 0]], ["Y", [0, 1, 0]], ["Z", [0, 0, 1]]]
        .map(([name, axis]) => ({ name, x: dot(axis, right), y: dot(axis, up), depth: dot(axis, dir) }))
        .sort((a, b) => a.depth - b.depth);
      context.lineWidth = 1.75;
      context.lineCap = "round";
      context.font = "600 10px system-ui, sans-serif";
      context.textAlign = "center";
      context.textBaseline = "middle";
      for (const axis of axes) {
        context.globalAlpha = 0.45 + 0.55 * (axis.depth + 1) / 2;
        context.strokeStyle = context.fillStyle = ink;
        context.beginPath();
        context.moveTo(size / 2, size / 2);
        context.lineTo(size / 2 + axis.x * 22, size / 2 - axis.y * 22);
        context.stroke();
        context.fillText(axis.name, size / 2 + axis.x * 31, size / 2 - axis.y * 31);
      }
      context.globalAlpha = 1;
    }

    function animateTo(goal, duration = 320) {
      const from = { azimuth: camera.azimuth, elevation: camera.elevation, distance: camera.distance, target: camera.target.slice() };
      const to = { ...from, ...goal };
      let turn = (to.azimuth - from.azimuth) % 360;
      if (turn > 180) turn -= 360;
      if (turn < -180) turn += 360;
      to.azimuth = from.azimuth + turn;
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) duration = 0;
      state.animation = { from, to, start: 0, duration };
      invalidate();
    }
    function stepAnimation(time) {
      const animation = state.animation;
      if (!animation.start) animation.start = time;
      const raw = animation.duration ? Math.min((time - animation.start) / animation.duration, 1) : 1;
      const t = raw < 0.5 ? 4 * raw ** 3 : 1 - (-2 * raw + 2) ** 3 / 2;
      const mix = (a, b) => a + (b - a) * t;
      camera.azimuth = mix(animation.from.azimuth, animation.to.azimuth);
      camera.elevation = mix(animation.from.elevation, animation.to.elevation);
      camera.distance = mix(animation.from.distance, animation.to.distance);
      camera.target = animation.from.target.map((v, i) => mix(v, animation.to.target[i]));
      state.dirty = true;
      if (raw >= 1) {
        state.animation = null;
        camera.azimuth = ((camera.azimuth + 180) % 360 + 360) % 360 - 180;
      }
    }
    function setView(name, animate = true) {
      const preset = name === "iso" ? home : PRESETS[name];
      if (!preset) return;
      camera.projection = preset.projection;
      const goal = { azimuth: preset.azimuth, elevation: preset.elevation };
      if (state.bounds) {
        const { low, high } = state.bounds;
        goal.target = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2];
        goal.distance = fitDistance();
      }
      if (animate) animateTo(goal);
      else Object.assign(camera, goal);
      invalidate();
      if (options.onView) options.onView(name, camera.projection);
    }
    function setProjection(mode) {
      camera.projection = mode === "orthographic" ? "orthographic" : "perspective";
      invalidate();
      if (options.onView) options.onView(null, camera.projection);
    }
    function zoom(factor, x, y) {
      const before = camera.distance;
      const limit = fitDistance();
      camera.distance = Math.min(Math.max(before * factor, limit * 0.04), limit * 12);
      if (x !== undefined) {
        const { right, up } = basis();
        const scale = (before - camera.distance) * Math.tan(FOV / 2);
        const nx = x / (state.width / state.ratio) * 2 - 1;
        const ny = 1 - y / (state.height / state.ratio) * 2;
        camera.target = add(add(camera.target, right, nx * scale * state.width / state.height), up, ny * scale);
      }
      invalidate();
    }
    function orbit(dx, dy) {
      camera.azimuth -= dx * 0.4;
      camera.elevation = Math.min(Math.max(camera.elevation + dy * 0.4, -12), 90);
      if (camera.elevation < 89.5 && options.onView) options.onView(null, camera.projection);
      invalidate();
    }
    function pan(dx, dy) {
      const { right, up } = basis();
      const scale = 2 * camera.distance * Math.tan(FOV / 2) / (state.height / state.ratio);
      camera.target = add(add(camera.target, right, -dx * scale), up, dy * scale);
      invalidate();
    }

    const pointers = new Map();
    let gesture = null;
    let hoverFrame = 0;
    function local(event) {
      const box = canvas.getBoundingClientRect();
      return [event.clientX - box.left, event.clientY - box.top];
    }
    canvas.addEventListener("pointerdown", event => {
      canvas.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId, local(event));
      state.animation = null;
      if (pointers.size === 1) {
        gesture = { mode: event.button === 0 && !event.shiftKey ? "orbit" : "pan", moved: 0, start: local(event) };
      } else if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        gesture = { mode: "pinch", span: Math.hypot(a[0] - b[0], a[1] - b[1]), center: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], moved: 9 };
      }
    });
    canvas.addEventListener("pointermove", event => {
      const position = local(event);
      if (!pointers.has(event.pointerId)) {
        if (options.onHover && !hoverFrame) {
          hoverFrame = requestAnimationFrame(() => {
            hoverFrame = 0;
            options.onHover(pick(position[0], position[1]), position);
          });
        }
        return;
      }
      const previous = pointers.get(event.pointerId);
      pointers.set(event.pointerId, position);
      if (!gesture) return;
      if (gesture.mode === "pinch" && pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        const span = Math.hypot(a[0] - b[0], a[1] - b[1]);
        const center = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        if (gesture.span > 0 && span > 0) zoom(gesture.span / span, center[0], center[1]);
        pan(center[0] - gesture.center[0], center[1] - gesture.center[1]);
        gesture.span = span;
        gesture.center = center;
        return;
      }
      const dx = position[0] - previous[0];
      const dy = position[1] - previous[1];
      gesture.moved += Math.abs(dx) + Math.abs(dy);
      if (gesture.moved < 3) return;
      if (options.onHover) options.onHover(null, position);
      if (gesture.mode === "orbit") orbit(dx, dy);
      else pan(dx, dy);
    });
    function release_(event) {
      const position = pointers.get(event.pointerId);
      pointers.delete(event.pointerId);
      if (gesture && gesture.mode !== "pinch" && gesture.moved < 3 && position && options.onPick && event.type === "pointerup") {
        options.onPick(pick(position[0], position[1]), position);
      }
      if (!pointers.size) gesture = null;
      else if (pointers.size === 1) gesture = { mode: "orbit", moved: 9, start: [...pointers.values()][0] };
    }
    canvas.addEventListener("pointerup", release_);
    canvas.addEventListener("pointercancel", release_);
    canvas.addEventListener("pointerleave", () => { if (options.onHover) options.onHover(null, null); });
    canvas.addEventListener("contextmenu", event => event.preventDefault());
    canvas.addEventListener("wheel", event => {
      event.preventDefault();
      const [x, y] = local(event);
      const delta = event.deltaMode === 1 ? event.deltaY * 32 : event.deltaY;
      zoom(Math.exp(Math.min(Math.max(delta, -240), 240) * 0.0016), x, y);
    }, { passive: false });
    canvas.addEventListener("dblclick", event => {
      const [x, y] = local(event);
      const hit = pick(x, y);
      if (hit) animateTo({ target: hit.point, distance: Math.max(camera.distance * 0.6, fitDistance() * 0.08) });
      else fit(true);
    });
    canvas.addEventListener("keydown", event => {
      const keys = { ArrowLeft: () => orbit(38, 0), ArrowRight: () => orbit(-38, 0), ArrowUp: () => orbit(0, 25), ArrowDown: () => orbit(0, -25),
        "+": () => zoom(0.85), "=": () => zoom(0.85), "-": () => zoom(1.18), f: () => fit(true), Home: () => setView("iso"),
        1: () => setView("iso"), 2: () => setView("top"), 3: () => setView("south"), 4: () => setView("east") };
      const action = keys[event.key];
      if (!action || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      action();
    });
    canvas.addEventListener("webglcontextlost", event => { event.preventDefault(); lost = true; });
    canvas.addEventListener("webglcontextrestored", () => { lost = false; setup(); invalidate(); });

    function setLabel(id, spec) {
      let label = labels.get(id);
      if (!spec) {
        if (label) { label.element.remove(); labels.delete(id); }
        invalidate();
        return;
      }
      if (!label) {
        label = { element: document.createElement("div") };
        overlay.append(label.element);
        labels.set(id, label);
      }
      const className = `viewport-label ${spec.className || ""}`.trim();
      if (label.element.className !== className) {
        label.element.className = className;
        label.width = 0;
      }
      if (label.text !== spec.text) {
        label.element.textContent = spec.text;
        label.text = spec.text;
        label.width = 0;
      }
      label.position = spec.position;
      label.visible = spec.visible !== false;
      invalidate();
    }
    function snapshot() {
      draw();
      return new Promise(resolve => canvas.toBlob(resolve, "image/png"));
    }
    function printable() {
      if (lost) return;
      readTheme();
      if (options.onPrint) options.onPrint();
      for (const label of labels.values()) label.width = 0;
      const width = Math.max(1, Math.round(host.clientWidth * 2));
      const height = Math.max(1, Math.round(host.clientHeight * 2));
      Object.assign(state, { width, height, ratio: 2 });
      canvas.width = width;
      canvas.height = height;
      draw();
      sheet.width = width;
      sheet.height = height;
      sheet.getContext("2d").drawImage(canvas, 0, 0);
    }
    function screened() {
      sheet.width = sheet.height = 0;
      for (const label of labels.values()) label.width = 0;
      resize();
      invalidate();
    }

    setup();
    resize();
    new ResizeObserver(resize).observe(host);
    new MutationObserver(() => { readTheme(); invalidate(); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { readTheme(); invalidate(); });
    window.addEventListener("beforeprint", printable);
    window.addEventListener("afterprint", screened);

    return {
      canvas, addMesh, addLines, addPoints, update, remove, fit, setView, setProjection, setLabel, project, pick, snapshot,
      invalidate, camera,
      has: id => objects.has(id),
      setGrid(visible) { state.grid = visible; invalidate(); },
      setBands(count) { state.bands = count; buildLuts(); invalidate(); },
      ramp(name) { return state.theme.ramps[name] || []; },
      ink() { return state.theme.ink; },
      refit(animate = false) { measure(); fit(animate); },
      setHome(view, apply = true) {
        home = { ...PRESETS.iso, ...view };
        if (apply) setView("iso", false);
      },
      focus(point, scale = 0.42) { animateTo({ target: point.slice(), distance: fitDistance() * scale }); },
      radius() { return state.radius; },
      bounds() { return state.bounds; },
    };
  }

  function arrow(from, to, radius, segments = 14) {
    const axis = sub(to, from);
    const length = Math.hypot(axis[0], axis[1], axis[2]);
    if (!(length > 0)) return new Float32Array(0);
    const z = axis.map(v => v / length);
    const helper = Math.abs(z[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
    let x = cross(helper, z);
    const xl = Math.hypot(x[0], x[1], x[2]);
    x = x.map(v => v / xl);
    const y = cross(z, x);
    const head = Math.min(length * 0.42, radius * 7);
    const neck = add(from, z, length - head);
    const ring = (center, r, i) => {
      const angle = i / segments * 2 * Math.PI;
      return add(add(center, x, Math.cos(angle) * r), y, Math.sin(angle) * r);
    };
    const out = [];
    for (let i = 0; i < segments; i++) {
      const a0 = ring(from, radius, i), a1 = ring(from, radius, i + 1);
      const b0 = ring(neck, radius, i), b1 = ring(neck, radius, i + 1);
      const c0 = ring(neck, radius * 2.6, i), c1 = ring(neck, radius * 2.6, i + 1);
      out.push(...a0, ...a1, ...b1, ...a0, ...b1, ...b0, ...from, ...a1, ...a0, ...b0, ...b1, ...c1, ...b0, ...c1, ...c0, ...c0, ...c1, ...to);
    }
    return new Float32Array(out);
  }

  window.WindformaViewport = { create, arrow, rampColor, parseColor, PRESETS };
})();
