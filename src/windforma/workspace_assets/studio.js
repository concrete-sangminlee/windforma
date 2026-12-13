(() => {
  "use strict";

  const Viewport = window.WindformaViewport;
  const MISSING = -1e30;
  const EDGE_LIMIT = 150000;
  const number = (value, digits = 3) => Number(value).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
  const signed = (value, digits = 3) => (value > 0 ? "+" : "") + number(value, digits);
  const idle = () => {};

  function tableOnly(host) {
    const ramp = name => getComputedStyle(host).getPropertyValue(`--ramp-${name}`).split(",")
      .map(part => Viewport.parseColor(part, null)).filter(Boolean);
    return { addMesh: idle, addLines: idle, addPoints: idle, update: idle, remove: idle, fit: idle, setView: idle, setLabel: idle,
      setGrid: idle, setBands: idle, setHome: idle, focus: idle, snapshot: () => null, has: () => false, ramp };
  }
  const FIELDS = {
    cp: { label: "Pressure coefficient Cp", scale: "Pressure coefficient", short: "Cp", unit: "", digits: 3 },
    pressure_pa: { label: "Pressure (Pa)", scale: "Gauge pressure", short: "Pressure", unit: " Pa", digits: 1 },
  };

  function niceLimit(value) {
    if (!(value > 0)) return 1;
    const power = Math.pow(10, Math.floor(Math.log10(value)));
    for (const step of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (step * power >= value * 0.999) return step * power;
    return 10 * power;
  }

  function featureEdges(points, triangles) {
    const seen = new Map();
    const normals = [];
    for (let t = 0; t < triangles.length; t += 3) {
      const [a, b, c] = [triangles[t], triangles[t + 1], triangles[t + 2]].map(id => [points[id * 3], points[id * 3 + 1], points[id * 3 + 2]]);
      const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
      const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
      const length = Math.hypot(n[0], n[1], n[2]) || 1;
      normals.push(n.map(value => value / length));
      for (let k = 0; k < 3; k++) {
        const i = triangles[t + k], j = triangles[t + (k + 1) % 3];
        const key = i < j ? `${i}:${j}` : `${j}:${i}`;
        const entry = seen.get(key);
        if (entry) entry.faces.push(t / 3);
        else seen.set(key, { i, j, faces: [t / 3] });
      }
    }
    const edges = [];
    for (const { i, j, faces } of seen.values()) {
      let sharp = faces.length !== 2;
      if (!sharp) {
        const [m, n] = [normals[faces[0]], normals[faces[1]]];
        sharp = m[0] * n[0] + m[1] * n[1] + m[2] * n[2] < 0.94;
      }
      if (sharp) edges.push(points[i * 3], points[i * 3 + 1], points[i * 3 + 2], points[j * 3], points[j * 3 + 1], points[j * 3 + 2]);
    }
    return edges;
  }

  function build(scene) {
    const faces = [];
    const meshes = {};
    for (const role of ["target", "context"]) {
      const positions = [];
      const faceIds = [];
      const edges = [];
      for (const part of scene.parts.filter(item => item.role === role)) {
        const points = part.points;
        const outlined = part.source !== "stl" && part.source !== "samples";
        const located = part.face_centres;
        let cursor = 0;
        for (let local = 0; local < part.face_count; local++) {
          const size = Array.isArray(part.sizes) ? part.sizes[local] : part.sizes;
          const ids = part.polys.slice(cursor, cursor + size);
          cursor += size;
          const centre = [0, 0, 0];
          for (const id of ids) for (let k = 0; k < 3; k++) centre[k] += points[id * 3 + k] / size;
          const face = { part, local, centre, ids, role };
          if (located) face.recorded = [located[local * 3], located[local * 3 + 1], located[local * 3 + 2]];
          if (part.pressure_file) face.row = part.csv_rows ? part.csv_rows[local] : local + 1;
          const index = faces.push(face) - 1;
          for (let k = 1; k < size - 1; k++) {
            for (const id of [ids[0], ids[k], ids[k + 1]]) positions.push(points[id * 3], points[id * 3 + 1], points[id * 3 + 2]);
            faceIds.push(index);
          }
          if (!outlined) continue;
          for (let k = 0; k < size; k++) {
            const a = ids[k], b = ids[(k + 1) % size];
            edges.push(points[a * 3], points[a * 3 + 1], points[a * 3 + 2], points[b * 3], points[b * 3 + 1], points[b * 3 + 2]);
          }
        }
        if (part.source === "stl") edges.push(...featureEdges(points, part.polys));
      }
      meshes[role] = { positions: new Float32Array(positions), faceIds, edges };
    }
    return { faces, meshes };
  }

  function start(section) {
    const host = section.querySelector("[data-viewport]");
    const status = section.querySelector("[data-studio-status]");
    const probe = section.querySelector("[data-probe]");
    const legend = section.querySelector("[data-legend]");
    const legendBar = section.querySelector("[data-legend-bar]");
    const fieldSelect = section.querySelector("[data-field]");
    const rangeSelect = section.querySelector("[data-range-mode]");
    const limitRow = section.querySelector("[data-custom-range]");
    const limitInput = section.querySelector("[data-range-limit]");
    const bandSelect = section.querySelector("[data-bands]");
    const extremes = section.querySelector("[data-extremes]");
    const surfaceSelect = section.querySelector("[data-surface]");
    const surfaceRow = section.querySelector("[data-surface-row]");
    const downloads = section.dataset.studioDownload || "";
    const selection = section.querySelector("[data-selection]");
    const facts = section.querySelector("[data-reference]");
    const liveBadge = section.querySelector("[data-live]");
    const live = { wanted: null, shown: null, total: null, busy: false, stopped: false };
    let scene, model, range = [-1, 1], pinned = null, hovered = null, windLabel = null, activeExtreme = null;

    const drawn = Viewport.create(host, {
      label: "Interactive 3D surface view. Drag to orbit, scroll to zoom, right-drag to pan. Values are listed in the tables below.",
      onHover: (hit, position) => hover(hit, position),
      onPick: hit => pin(hit && (hit.id === "target" || hit.id === "context") ? hit.face : null),
      onView: name => {
        for (const button of section.querySelectorAll("[data-view]")) button.setAttribute("aria-pressed", String(button.dataset.view === name));
      },
    });
    const view = drawn || tableOnly(host);
    if (!drawn) {
      status.textContent = "";
      for (const control of section.querySelectorAll(".studio-toolbar button, [data-layer]:not([data-layer=context]), [data-bands]")) control.disabled = true;
    }

    const field = () => fieldSelect.value;
    const hasField = name => scene.has_pressure && name in FIELDS;
    function valueOf(face, name) {
      const values = face.part[name];
      return values ? values[face.local] : null;
    }
    function values(role, name) {
      const mesh = model.meshes[role];
      const out = new Float32Array(mesh.positions.length / 3);
      mesh.faceIds.forEach((index, triangle) => {
        const value = name in FIELDS ? valueOf(model.faces[index], name) : null;
        out.fill(value === null || value === undefined ? MISSING : value, triangle * 3, triangle * 3 + 3);
      });
      return out;
    }
    function targetValues(name) {
      return model.faces.filter(face => face.role === "target").map(face => valueOf(face, name)).filter(value => value !== null && value !== undefined);
    }
    function colorOf(name) {
      return getComputedStyle(section).getPropertyValue(name).trim();
    }

    function paint() {
      const name = field();
      const active = hasField(name);
      legend.hidden = !active;
      rangeSelect.disabled = bandSelect.disabled = !active;
      limitRow.hidden = !active || rangeSelect.value !== "custom";
      if (active) {
        const data = targetValues(name);
        const peak = data.reduce((most, value) => Math.max(most, Math.abs(value)), 0);
        let limit = niceLimit(peak);
        if (rangeSelect.value === "custom") {
          const typed = Number(limitInput.value);
          if (typed > 0 && Number.isFinite(typed)) limit = typed;
          else limitInput.value = String(limit);
        }
        range = [-limit, limit];
        view.setBands(Number(bandSelect.value));
        for (const role of ["target", "context"]) {
          if (view.has(role)) view.update(role, { values: values(role, name), ramp: "diverging", range });
        }
        drawLegend(name);
      } else {
        for (const role of ["target", "context"]) if (view.has(role)) view.update(role, { ramp: null });
      }
      markExtremes();
      describe();
    }

    function drawLegend(name) {
      const stops = view.ramp("diverging");
      const bands = Number(bandSelect.value);
      const context = legendBar.getContext("2d");
      const width = legendBar.width;
      for (let x = 0; x < width; x++) {
        let t = (x + 0.5) / width;
        if (bands > 0) t = (Math.floor(t * bands) + 0.5) / bands;
        const color = Viewport.rampColor(stops, t);
        context.fillStyle = `rgb(${Math.round(color[0] * 255)},${Math.round(color[1] * 255)},${Math.round(color[2] * 255)})`;
        context.fillRect(x, 0, 1, legendBar.height);
      }
      const spec = FIELDS[name];
      section.querySelector("[data-legend-title]").textContent = live.shown === null ? spec.label
        : `${spec.label} · iteration ${live.shown.toLocaleString("en-US")}`;
      legend.setAttribute("aria-label", `${spec.scale} colour scale`);
      section.querySelector("[data-legend-min]").textContent = `${number(range[0], spec.digits)} suction`;
      section.querySelector("[data-legend-mid]").textContent = "0";
      section.querySelector("[data-legend-max]").textContent = `${signed(range[1], spec.digits)} pressure`;
    }

    function surfaceRoles(name) {
      const roles = [];
      for (const role of ["target", "context"]) {
        if (role === "context" && !section.querySelector('[data-layer="context"]').checked) continue;
        if (model.faces.some(face => face.role === role && valueOf(face, name) !== null && valueOf(face, name) !== undefined)) roles.push(role);
      }
      return roles;
    }
    function extremeFaces(name, role) {
      let low = null, high = null;
      for (const face of model.faces) {
        if (face.role !== role) continue;
        const value = valueOf(face, name);
        if (value === null || value === undefined) continue;
        if (!low || value < low.value) low = { face, value };
        if (!high || value > high.value) high = { face, value };
      }
      return low ? [["Minimum", low], ["Maximum", high]] : [];
    }

    function markExtremes() {
      const name = field();
      extremes.replaceChildren();
      const roles = hasField(name) ? surfaceRoles(name) : [];
      if (!roles.includes(surfaceSelect.value)) surfaceSelect.value = "target";
      surfaceRow.hidden = roles.length < 2;
      const found = roles.length ? extremeFaces(name, surfaceSelect.value) : [];
      if (!found.length) {
        view.remove("extremes");
        view.setLabel("extreme-0", null);
        view.setLabel("extreme-1", null);
        activeExtreme = null;
        const note = document.createElement("li");
        note.textContent = scene.has_pressure ? "Choose a result to list its extremes." : "Solve the case to see surface pressures.";
        extremes.append(note);
        return;
      }
      const spec = FIELDS[name];
      const stops = view.ramp("diverging");
      const centers = [];
      const colors = [];
      found.forEach(([label, item], index) => {
        const color = Viewport.rampColor(stops, index ? 0.93 : 0.07);
        centers.push(...item.face.centre);
        colors.push(color[0], color[1], color[2], 1);
        view.setLabel(`extreme-${index}`, { position: item.face.centre, text: `${label === "Minimum" ? "Min" : "Max"} ${signed(item.value, spec.digits)}${spec.unit}`,
          className: index ? "is-below" : "is-above" });
        const row = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        const swatch = document.createElement("i");
        swatch.style.background = `rgb(${color.slice(0, 3).map(v => Math.round(v * 255)).join(",")})`;
        const text = document.createElement("span");
        text.textContent = `${label} ${spec.short}`;
        const value = document.createElement("b");
        value.textContent = `${signed(item.value, spec.digits)}${spec.unit}`;
        button.append(swatch, text, value);
        button.setAttribute("aria-pressed", String(activeExtreme === label));
        button.addEventListener("click", () => {
          activeExtreme = activeExtreme === label ? null : label;
          for (const other of extremes.querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === button && activeExtreme === label));
          if (activeExtreme) {
            view.focus(item.face.centre);
            pin(model.faces.indexOf(item.face), true);
          } else {
            pin(null);
          }
        });
        row.append(button);
        extremes.append(row);
        if (activeExtreme === label) pin(model.faces.indexOf(item.face), true);
      });
      view.addPoints("extremes", { centers, colors, size: 11, overlay: true, bounded: false });
    }

    function describe() {
      const target = model.faces.filter(face => face.role === "target");
      const source = scene.parts.find(part => part.role === "target").source;
      const kind = source === "openfoam" ? "OpenFOAM wall faces" : source === "stl" ? "STL triangles" : "faces from the case inputs";
      const parts = [`${target.length.toLocaleString("en-US")} ${kind}`];
      const name = field();
      if (live.shown !== null) {
        parts.unshift(live.stopped ? "Last preview before the run stopped, not a result" : "Live preview of the running solve, not a result");
      } else if (hasField(name)) {
        const data = targetValues(name);
        const spec = FIELDS[name];
        parts.push(`${spec.short} ${number(Math.min(...data), spec.digits)} to ${number(Math.max(...data), spec.digits)}${spec.unit}`);
      }
      if (scene.wind) parts.push(`Wind from ${number(scene.wind.from_deg, 2)}°`);
      const text = parts.concat(scene.notes).join(" · ");
      if (status.textContent !== text) status.textContent = text;
    }

    function outline(id, face, color) {
      if (!face) {
        view.remove(id);
        return;
      }
      const points = face.part.points;
      const segments = [];
      face.ids.forEach((a, k) => {
        const b = face.ids[(k + 1) % face.ids.length];
        segments.push(points[a * 3], points[a * 3 + 1], points[a * 3 + 2], points[b * 3], points[b * 3 + 1], points[b * 3 + 2]);
      });
      view.addLines(id, { segments, color, width: 2.5, overlay: true, bounded: false });
    }

    function rows(face) {
      const out = [];
      for (const [name, spec] of Object.entries(FIELDS)) {
        const value = valueOf(face, name);
        if (value !== null && value !== undefined) out.push([spec.short, `${signed(value, spec.digits)}${spec.unit}`]);
      }
      out.push(["Surface", face.part.label], [face.row ? "CSV data row" : "Face", (face.row || face.local + 1).toLocaleString("en-US")],
        ["Centre", `${number(face.centre[0], 2)}, ${number(face.centre[1], 2)}, ${number(face.centre[2], 2)} m`]);
      return out;
    }
    function detail(face) {
      const heading = document.createElement("p");
      heading.className = "face-heading";
      heading.dataset.faceHeading = "";
      heading.textContent = face.row ? `${face.part.label} · CSV data row ${face.row.toLocaleString("en-US")}`
        : `${face.part.label} · face ${(face.local + 1).toLocaleString("en-US")}`;
      const table = document.createElement("dl");
      table.className = "inspector-facts";
      const add = (label, value, key) => {
        const term = document.createElement("dt");
        term.textContent = label;
        const item = document.createElement("dd");
        item.textContent = value;
        item.dataset[key] = "";
        table.append(term, item);
      };
      const cp = valueOf(face, "cp"), pressure = valueOf(face, "pressure_pa");
      if (cp !== null && cp !== undefined) add("Cp", cp.toFixed(3), "faceCp");
      if (pressure !== null && pressure !== undefined) add("Gauge pressure", `${pressure.toFixed(2)} Pa`, "facePressure");
      const centre = face.recorded || face.centre;
      add("Face centre", `${centre.map(value => value.toFixed(3)).join(", ")} m`, "faceCentre");
      const parts = [heading, table];
      if (face.part.pressure_file && downloads) {
        const link = document.createElement("a");
        link.className = "secondary";
        link.href = `${downloads}&file=${encodeURIComponent(face.part.pressure_file)}`;
        link.textContent = "Source pressure CSV";
        parts.push(link);
      }
      return parts;
    }
    function list(entries) {
      const table = document.createElement("dl");
      table.className = "inspector-facts";
      for (const [label, value] of entries) {
        const term = document.createElement("dt");
        term.textContent = label;
        const detail = document.createElement("dd");
        detail.textContent = value;
        table.append(term, detail);
      }
      return table;
    }

    function hover(hit, position) {
      const face = hit && (hit.id === "target" || hit.id === "context") ? model.faces[hit.face] : null;
      if (face === hovered) {
        if (face && position) place(position);
        return;
      }
      hovered = face;
      outline("hover", face, Viewport.parseColor(colorOf("--viewport-ink"), [0, 0, 0, 1]));
      if (!face || !position) {
        probe.hidden = true;
        return;
      }
      const name = hasField(field()) ? field() : hasField("cp") ? "cp" : null;
      const entries = rows(face);
      const heading = document.createElement("strong");
      if (name && valueOf(face, name) !== null) {
        heading.textContent = `${FIELDS[name].short} ${signed(valueOf(face, name), FIELDS[name].digits)}${FIELDS[name].unit}`;
      } else {
        heading.textContent = face.part.label;
      }
      probe.replaceChildren(heading, list(entries.filter(([label]) => !name || label !== FIELDS[name].short)));
      probe.hidden = false;
      place(position);
    }
    function place(position) {
      const bounds = host.getBoundingClientRect();
      const width = probe.offsetWidth, height = probe.offsetHeight;
      let x = position[0] + 16, y = position[1] + 16;
      if (x + width > bounds.width - 8) x = position[0] - width - 12;
      if (y + height > bounds.height - 8) y = position[1] - height - 12;
      probe.style.transform = `translate(${Math.max(8, x)}px, ${Math.max(8, y)}px)`;
    }

    function pin(index, fromExtreme = false) {
      pinned = index === null || index === undefined || index < 0 ? null : model.faces[index];
      outline("pinned", pinned, Viewport.parseColor(colorOf("--accent"), [0, 0.5, 0.4, 1]));
      if (!fromExtreme && activeExtreme) {
        activeExtreme = null;
        for (const button of extremes.querySelectorAll("button")) button.setAttribute("aria-pressed", "false");
      }
      if (!pinned) {
        const note = document.createElement("p");
        note.textContent = "Hover a face to read its value. Click a face or an extreme to keep it here.";
        selection.replaceChildren(note);
        return;
      }
      selection.replaceChildren(...detail(pinned));
    }

    function windArrow() {
      if (!scene.wind) return;
      const positions = model.meshes.target.positions;
      const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
      for (let i = 0; i < positions.length; i += 3) for (let k = 0; k < 3; k++) {
        low[k] = Math.min(low[k], positions[i + k]);
        high[k] = Math.max(high[k], positions[i + k]);
      }
      const [tx, ty] = scene.wind.towards_xy;
      const centre = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2];
      const height = high[2] - low[2];
      const reach = Math.hypot(high[0] - low[0], high[1] - low[1]) / 2;
      const length = Math.max(height * 0.4, reach * 0.8);
      const z = low[2] + height * 0.72;
      const tail = [centre[0] - tx * (reach * 1.25 + length), centre[1] - ty * (reach * 1.25 + length), z];
      const tip = [tail[0] + tx * length, tail[1] + ty * length, z];
      const color = Viewport.parseColor(colorOf("--series-2"), [0.96, 0.45, 0.19, 1]);
      view.addMesh("wind", { positions: Viewport.arrow(tail, tip, length * 0.022), color, shade: 0.55 });
      windLabel = { position: [tail[0], tail[1], z + length * 0.16], text: `Wind from ${number(scene.wind.from_deg, 2)}°`, className: "is-plain" };
      labelWind();
    }

    function layerOn(name) {
      return section.querySelector(`[data-layer="${name}"]`).checked;
    }

    function labelWind() {
      view.setLabel("wind", windLabel && layerOn("wind") && !layerOn("domain") ? windLabel : null);
    }

    function domainBox(visible) {
      for (const side of Object.keys(scene.domain.patches)) view.setLabel(`domain-${side}`, null);
      if (!visible) {
        view.remove("domain");
        return;
      }
      const { low, high, patches } = scene.domain;
      const ink = Viewport.parseColor(colorOf("--viewport-ink"), [0, 0, 0, 1]);
      const plain = [ink[0], ink[1], ink[2], 0.65];
      const inlet = Viewport.parseColor(colorOf("--series-2"), [0.96, 0.45, 0.19, 1]);
      const tone = sides => sides.some(side => patches[side] === "inlet") ? inlet : plain;
      const x = [low[0], high[0]], y = [low[1], high[1]], z = [low[2], high[2]];
      const segments = [], colors = [];
      const edge = (from, to, sides) => {
        segments.push(...from, ...to);
        colors.push(...tone(sides));
      };
      for (const level of z) {
        edge([x[0], y[0], level], [x[1], y[0], level], ["y_low"]);
        edge([x[0], y[1], level], [x[1], y[1], level], ["y_high"]);
        edge([x[0], y[0], level], [x[0], y[1], level], ["x_low"]);
        edge([x[1], y[0], level], [x[1], y[1], level], ["x_high"]);
      }
      for (const i of [0, 1]) for (const j of [0, 1]) {
        edge([x[i], y[j], z[0]], [x[i], y[j], z[1]], [i ? "x_high" : "x_low", j ? "y_high" : "y_low"]);
      }
      view.addLines("domain", { segments, colors: new Float32Array(colors), color: plain, width: 1.5 });
      const centre = [(x[0] + x[1]) / 2, (y[0] + y[1]) / 2];
      const places = { x_low: [x[0], centre[1]], x_high: [x[1], centre[1]], y_low: [centre[0], y[0]], y_high: [centre[0], y[1]] };
      for (const [side, patch] of Object.entries(patches)) {
        if (patch === "sides") continue;
        view.setLabel(`domain-${side}`, { position: [places[side][0], places[side][1], z[1]], text: patch === "inlet" ? "Inlet" : "Outlet",
          className: "is-plain" });
      }
    }

    function drawSurfaces() {
      const surface = Viewport.parseColor(colorOf("--viewport-surface"), [0.8, 0.82, 0.85, 1]);
      const context = Viewport.parseColor(colorOf("--viewport-context"), [0.66, 0.7, 0.74, 1]);
      const ink = Viewport.parseColor(colorOf("--viewport-ink"), [0, 0, 0, 1]);
      const edgeToggle = section.querySelector('[data-layer="edges"]');
      const contextToggle = section.querySelector('[data-layer="context"]');
      view.addMesh("target", { positions: model.meshes.target.positions, faceIds: model.meshes.target.faceIds, color: surface, pickable: true });
      if (model.meshes.target.edges.length / 6 <= EDGE_LIMIT) {
        view.addLines("edges", { segments: model.meshes.target.edges, color: [ink[0], ink[1], ink[2], 0.28], width: 1,
          visible: edgeToggle.checked });
      } else {
        view.remove("edges");
        edgeToggle.checked = false;
        edgeToggle.disabled = true;
      }
      if (model.meshes.context.positions.length) {
        view.addMesh("context", { positions: model.meshes.context.positions, faceIds: model.meshes.context.faceIds, color: context,
          pickable: true, visible: contextToggle.checked });
        view.addLines("context-edges", { segments: model.meshes.context.edges, color: [ink[0], ink[1], ink[2], 0.18], width: 1,
          visible: contextToggle.checked && edgeToggle.checked });
      } else {
        contextToggle.checked = false;
        contextToggle.disabled = true;
        contextToggle.closest("label").hidden = true;
      }
    }

    function showLive(data) {
      const complete = data.parts.every(part => part.points);
      if (complete) {
        const roles = new Set(data.parts.map(part => part.role));
        scene.parts = scene.parts.filter(part => !roles.has(part.role)).concat(data.parts);
        model = build(scene);
        hover(null);
        drawSurfaces();
        pin(null);
        if (!scene.has_pressure) {
          scene.has_pressure = true;
          for (const option of fieldSelect.options) option.disabled = false;
          fieldSelect.value = "cp";
        }
      } else {
        const known = data.parts.map(values => scene.parts.find(part => part.id === values.id && part.source === "openfoam"));
        if (known.some((part, index) => !part || part.face_count !== data.parts[index].face_count)) return false;
        known.forEach((part, index) => {
          part.cp = data.parts[index].cp;
          part.pressure_pa = data.parts[index].pressure_pa;
        });
      }
      live.shown = data.iteration;
      live.total = data.iterations;
      const buttons = () => Array.from(extremes.querySelectorAll("button"));
      const focused = buttons().indexOf(document.activeElement);
      paint();
      if (focused >= 0 && buttons()[focused]) buttons()[focused].focus();
      if (pinned && !activeExtreme) selection.replaceChildren(...detail(pinned));
      markLive();
      return true;
    }

    function markLive() {
      if (live.shown === null) return;
      liveBadge.hidden = false;
      liveBadge.dataset.state = live.stopped ? "stopped" : "live";
      section.querySelector("[data-live-title]").textContent = live.stopped ? "Preview stopped" : "Live preview";
      section.querySelector("[data-live-count]").textContent =
        `Iteration ${live.shown.toLocaleString("en-US")} of ${live.total.toLocaleString("en-US")}`;
      section.querySelector("[data-live-note]").textContent = live.stopped
        ? "The run stopped here. Not a result." : "Unconverged pressure, not a result.";
    }

    async function fetchLive() {
      while (live.wanted !== null && live.wanted !== live.shown) {
        const url = new URL(section.dataset.studio, location.href);
        url.searchParams.set("live", String(live.wanted));
        if (live.shown !== null) url.searchParams.set("values", "1");
        const response = await fetch(url, { cache: "no-store" });
        if (!response.ok) return;
        if (!showLive(await response.json())) live.shown = null;
      }
    }

    function followLive() {
      if (live.busy || !scene || live.wanted === null) return;
      live.busy = true;
      fetchLive().catch(idle).finally(() => { live.busy = false; });
    }

    document.addEventListener("windforma:surface-preview", event => {
      if (event.detail.stopped) {
        live.stopped = true;
        live.wanted = null;
        markLive();
        if (live.shown !== null) describe();
        return;
      }
      live.wanted = event.detail.iteration;
      followLive();
    });

    function show(data) {
      scene = data;
      model = build(scene);
      drawSurfaces();
      windArrow();
      if (scene.domain && layerOn("domain")) domainBox(true);
      if (scene.wind) {
        const [tx, ty] = scene.wind.towards_xy;
        view.setHome({ azimuth: Math.atan2(-ty, -tx) * 180 / Math.PI - 38, elevation: 20 }, false);
      }
      view.setView("iso", false);
      if (!scene.wind) section.querySelector('[data-layer="wind"]').closest("label").hidden = true;
      if (!scene.domain) section.querySelector('[data-layer="domain"]').closest("label").hidden = true;
      if (!scene.has_pressure) {
        fieldSelect.value = "none";
        for (const option of fieldSelect.options) option.disabled = option.value !== "none";
      }
      if (facts && scene.wind) {
        facts.replaceChildren(list([
          ["Reference speed", `${number(scene.wind.reference_speed_m_s, 2)} m/s`],
          ["Reference height", `${number(scene.wind.reference_height_m, 2)} m`],
          ["Dynamic pressure", `${number(scene.wind.dynamic_pressure_pa, 1)} Pa`],
          ["Flow domain", `${[0, 1, 2].map(k => number(scene.domain.high[k] - scene.domain.low[k], 1)).join(" × ")} m`],
        ]));
      }
      paint();
      pin(null);
      followLive();
    }

    fieldSelect.addEventListener("change", () => {
      if (!hasField(field())) pin(null);
      paint();
    });
    surfaceSelect.addEventListener("change", markExtremes);
    rangeSelect.addEventListener("change", paint);
    bandSelect.addEventListener("change", paint);
    limitInput.addEventListener("change", paint);
    for (const toggle of section.querySelectorAll("[data-layer]")) {
      toggle.addEventListener("change", () => {
        const name = toggle.dataset.layer;
        if (name === "grid") view.setGrid(toggle.checked);
        else if (name === "wind") {
          view.update("wind", { visible: toggle.checked });
          labelWind();
        } else if (name === "context") {
          view.update("context", { visible: toggle.checked });
          view.update("context-edges", { visible: toggle.checked && section.querySelector('[data-layer="edges"]').checked });
          if (!toggle.checked && pinned && pinned.role === "context" && !activeExtreme) pin(null);
          markExtremes();
        } else if (name === "edges") {
          view.update("edges", { visible: toggle.checked });
          view.update("context-edges", { visible: toggle.checked && section.querySelector('[data-layer="context"]').checked });
        } else if (name === "domain") {
          domainBox(toggle.checked);
          labelWind();
          view.refit(true);
        }
      });
    }
for (const button of section.querySelectorAll("[data-view]")) button.addEventListener("click", () => view.setView(button.dataset.view));
    section.querySelector('[data-action="fit"]').addEventListener("click", () => view.fit(true));
    section.querySelector('[data-action="snapshot"]').addEventListener("click", async () => {
      const image = await createImageBitmap(await view.snapshot());
      const sheet = document.createElement("canvas");
      sheet.width = image.width;
      sheet.height = image.height;
      const context = sheet.getContext("2d");
      const gradient = context.createLinearGradient(0, 0, 0, sheet.height);
      gradient.addColorStop(0, colorOf("--viewport-top"));
      gradient.addColorStop(1, colorOf("--viewport-bottom"));
      context.fillStyle = gradient;
      context.fillRect(0, 0, sheet.width, sheet.height);
      context.drawImage(image, 0, 0);
      const scale = sheet.width / host.clientWidth;
      context.fillStyle = colorOf("--viewport-ink");
      context.font = `${12 * scale}px system-ui, sans-serif`;
      if (!legend.hidden) {
        const width = 240 * scale, x = sheet.width - width - 16 * scale, y = sheet.height - 44 * scale;
        context.fillText(section.querySelector("[data-legend-title]").textContent, x, y - 8 * scale);
        context.drawImage(legendBar, x, y, width, 10 * scale);
        context.fillText(section.querySelector("[data-legend-min]").textContent, x, y + 26 * scale);
        context.textAlign = "right";
        context.fillText(section.querySelector("[data-legend-max]").textContent, x + width, y + 26 * scale);
        context.textAlign = "left";
      }
      const caption = live.shown === null ? status.textContent
        : `${section.querySelector("[data-live-count]").textContent} · ${status.textContent}`;
      context.fillText(caption, 16 * scale, sheet.height - 16 * scale);
      sheet.toBlob(blob => {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = `${section.dataset.studioName || "windforma"}-surface.png`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      }, "image/png");
    });
    new MutationObserver(() => { if (scene) requestAnimationFrame(() => { recolor(); paint(); }); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    function recolor() {
      const ink = Viewport.parseColor(colorOf("--viewport-ink"), [0, 0, 0, 1]);
      view.update("target", { color: Viewport.parseColor(colorOf("--viewport-surface"), [0.8, 0.82, 0.85, 1]) });
      view.update("context", { color: Viewport.parseColor(colorOf("--viewport-context"), [0.66, 0.7, 0.74, 1]) });
      view.update("edges", { color: [ink[0], ink[1], ink[2], 0.28] });
      view.update("context-edges", { color: [ink[0], ink[1], ink[2], 0.18] });
      view.update("wind", { color: Viewport.parseColor(colorOf("--series-2"), [0.96, 0.45, 0.19, 1]) });
      if (scene.domain && view.has("domain")) domainBox(true);
    }

    fetch(section.dataset.studio, { cache: "no-store" }).then(async response => {
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "The surface could not be loaded.");
      show(data);
    }).catch(error => {
      status.textContent = error.message || "The surface could not be loaded.";
    });
  }

  for (const section of document.querySelectorAll("[data-studio]")) start(section);
})();
