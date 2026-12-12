(() => {
  "use strict";

  const Viewport = window.WindformaViewport;
  const Charts = window.WindformaCharts;
  const format = (value, digits = 2) => Number(value).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
  const signed = (value, digits = 2) => (value > 0 ? "+" : "") + Number(value).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });

  function start(root) {
    const stage = root.querySelector("[data-frame-stage]");
    const host = stage.querySelector("[data-viewport]");
    const display = root.querySelector("[data-display]");
    const scaleInput = root.querySelector("[data-scale]");
    const scaleOutput = root.querySelector("[data-scale-output]");
    const transport = root.querySelector("[data-transport]");
    const playButton = root.querySelector("[data-play]");
    const timeInput = root.querySelector("[data-time]");
    const timeOutput = root.querySelector("[data-time-output]");
    const speedSelect = root.querySelector("[data-speed]");
    const status = root.querySelector("[data-frame-status]");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let record, geometry, view, roofChart, loadLabel;
    let playing = false, clock = 0, lastFrame = 0, step = 0, modePhase = Math.PI / 2;

    const colorOf = name => getComputedStyle(root).getPropertyValue(name).trim();
    const rgba = (name, alpha, fallback) => {
      const color = Viewport.parseColor(colorOf(name), fallback);
      return [color[0], color[1], color[2], alpha];
    };

    function prepare() {
      const xs = record.frame.column_lines_x_m, ys = record.frame.column_lines_y_m;
      const base = record.levels[0].z_m - record.levels[0].height_m;
      const zs = [base, ...record.levels.map(level => level.z_m)];
      const members = [];
      for (let k = 1; k < zs.length; k++) {
        for (const x of xs) for (const y of ys) members.push([[x, y, k - 1], [x, y, k]]);
        for (const y of ys) for (let i = 0; i < xs.length - 1; i++) members.push([[xs[i], y, k], [xs[i + 1], y, k]]);
        for (const x of xs) for (let j = 0; j < ys.length - 1; j++) members.push([[x, ys[j], k], [x, ys[j + 1], k]]);
      }
      const joints = [];
      for (let k = 0; k < zs.length; k++) for (const x of xs) for (const y of ys) joints.push([x, y, k]);
      const height = zs[zs.length - 1] - base;
      geometry = { xs, ys, zs, members, joints, height, centre: record.frame.mass_center_xy_m,
        plan: Math.max(xs[xs.length - 1] - xs[0], ys[ys.length - 1] - ys[0]) };
    }

    function place(point, motion, scale, out, offset) {
      const [x, y, k] = point;
      let dx = 0, dy = 0;
      if (k > 0) {
        const level = motion[k - 1];
        dx = (level[0] - level[2] * (y - geometry.centre[1])) * scale;
        dy = (level[1] + level[2] * (x - geometry.centre[0])) * scale;
      }
      out[offset] = x + dx;
      out[offset + 1] = y + dy;
      out[offset + 2] = geometry.zs[k];
    }
    function segments(motion, scale) {
      const out = new Float32Array(geometry.members.length * 6);
      geometry.members.forEach((member, index) => {
        place(member[0], motion, scale, out, index * 6);
        place(member[1], motion, scale, out, index * 6 + 3);
      });
      return out;
    }
    function centres(motion, scale) {
      const out = new Float32Array(geometry.joints.length * 3);
      geometry.joints.forEach((joint, index) => place(joint, motion, scale, out, index * 3));
      return out;
    }

    const still = () => record.levels.map(() => [0, 0, 0]);
    const staticMotion = () => record.levels.map(level => [level.static.ux_m, level.static.uy_m, level.static.rz_rad]);
    const historyMotion = index => record.levels.map(level => [level.history.ux_m[index], level.history.uy_m[index], level.history.rz_rad[index]]);
    function modeMotion(mode, phase) {
      const factor = Math.sin(phase);
      return mode.shape.map(row => [row.ux_m * factor, row.uy_m * factor, row.rz_rad * factor]);
    }
    function amplitude(motion) {
      const reach = geometry.plan / 2;
      return motion.reduce((most, level) => Math.max(most, Math.hypot(level[0], level[1]) + Math.abs(level[2]) * reach), 0);
    }

    function kind() {
      return display.value === "static" || display.value === "history" ? display.value : "mode";
    }
    function currentMode() {
      return record.modes[Number(display.value.replace("mode-", "")) - 1];
    }
    function baseAmplitude() {
      if (kind() === "mode") return amplitude(modeMotion(currentMode(), Math.PI / 2));
      const peak = record.levels.reduce((most, level) => Math.max(most, Math.abs(level.peak_displacement_m.x.signed), Math.abs(level.peak_displacement_m.y.signed)), 0);
      return Math.max(peak, amplitude(staticMotion()));
    }
    function scale() {
      const target = geometry.height * 0.075 * Number(scaleInput.value);
      const size = baseAmplitude();
      return size > 0 ? target / size : 1;
    }

    function motionNow() {
      if (kind() === "static") return staticMotion();
      if (kind() === "history") return historyMotion(step);
      return modeMotion(currentMode(), modePhase);
    }

    function render() {
      const motion = motionNow();
      const factor = scale();
      view.update("frame", { segments: segments(motion, factor) });
      view.update("joints", { centers: centres(motion, factor) });
      const roof = motion[motion.length - 1];
      const top = geometry.zs[geometry.zs.length - 1];
      let text;
      if (kind() === "mode") {
        const mode = currentMode();
        text = `Mode ${mode.mode} · ${format(mode.period_s, 3)} s · ${format(mode.frequency_hz, 3)} Hz`;
      } else {
        text = `Roof ${signed(roof[0] * 1000)} mm X · ${signed(roof[1] * 1000)} mm Y`;
      }
      view.setLabel("roof", { position: [geometry.centre[0] + (roof[0] - roof[2] * 0) * factor, geometry.centre[1] + roof[1] * factor, top + geometry.height * 0.05],
        text, className: "is-above" });
      const shown = kind() === "mode" ? "mode shape, normalised" : `displacement × ${format(factor, 0)}`;
      scaleOutput.textContent = kind() === "mode" ? "normalised" : `× ${format(factor, 0)}`;
      status.textContent = `${record.frame.column_count} columns · ${record.frame.beam_count} beams · ${shown}`;
      if (kind() === "history") {
        const time = record.time_s[step];
        timeInput.value = String(step);
        timeOutput.textContent = `${time.toFixed(2)} s`;
        if (roofChart) roofChart.setCursor(time);
      } else if (roofChart) {
        roofChart.setCursor(null);
      }
    }

    function setPlaying(next) {
      playing = next && !(kind() === "static");
      playButton.setAttribute("aria-pressed", String(playing));
      playButton.setAttribute("aria-label", playing ? "Pause" : "Play");
      playButton.querySelector("[data-icon-play]").hidden = playing;
      playButton.querySelector("[data-icon-pause]").hidden = !playing;
      lastFrame = 0;
      if (playing) view.invalidate();
    }

    function advance(time) {
      if (!playing) return false;
      const elapsed = lastFrame ? Math.min((time - lastFrame) / 1000, 0.1) : 0;
      lastFrame = time;
      if (kind() === "history") {
        clock += elapsed * Number(speedSelect.value);
        const end = record.time_s[record.time_s.length - 1];
        if (clock >= end) clock = 0;
        step = Math.min(record.time_s.length - 1, Math.round(clock / record.time_step_s));
      } else {
        modePhase += elapsed * 2 * Math.PI / 2.4;
      }
      render();
      return true;
    }

    function arrows() {
      const peak = record.loads.reduce((most, load) => Math.max(most, Math.hypot(load.at_mass_center[0], load.at_mass_center[1])), 0);
      if (!(peak > 0)) return;
      const reach = geometry.plan * 0.55;
      const positions = [];
      record.loads.forEach((load, index) => {
        const [fx, fy] = load.at_mass_center;
        const size = Math.hypot(fx, fy);
        if (size < peak * 0.02) return;
        const length = reach * size / peak;
        const z = geometry.zs[index + 1];
        const edge = geometry.plan * 0.62;
        const tip = [geometry.centre[0] - fx / size * edge, geometry.centre[1] - fy / size * edge, z];
        const tail = [tip[0] - fx / size * length, tip[1] - fy / size * length, z];
        positions.push(...Viewport.arrow(tail, tip, geometry.plan * 0.012, 10));
      });
      view.addMesh("loads", { positions, color: rgba("--series-2", 1, [0.96, 0.45, 0.19, 1]), shade: 0.5 });
      const roofLoad = record.loads[record.loads.length - 1].at_mass_center;
      const total = Math.hypot(record.applied_at_origin[0], record.applied_at_origin[1]);
      const size = Math.hypot(roofLoad[0], roofLoad[1]) || 1;
      loadLabel = { position: [geometry.centre[0] - roofLoad[0] / size * geometry.plan * 1.25,
        geometry.centre[1] - roofLoad[1] / size * geometry.plan * 1.25, geometry.zs[geometry.zs.length - 1]],
        text: `Story loads · ${format(total / 1000, 1)} kN base shear`, className: "is-plain" };
      showLoads();
    }
    function showLoads() {
      if (!loadLabel) return;
      const visible = kind() !== "mode";
      view.update("loads", { visible });
      view.setLabel("loads", { ...loadLabel, visible });
    }

    function recolor() {
      view.update("ghost", { color: rgba("--viewport-ink", 0.16, [0, 0, 0, 1]) });
      view.update("frame", { color: rgba("--series-1", 1, [0.15, 0.49, 0.88, 1]) });
      view.update("joints", { color: rgba("--series-1", 1, [0.15, 0.49, 0.88, 1]) });
      view.update("loads", { color: rgba("--series-2", 1, [0.96, 0.45, 0.19, 1]) });
    }

    function charts() {
      const drift = root.querySelector('[data-chart="drift"]');
      const roof = root.querySelector('[data-chart="roof"]');
      const references = [];
      let driftNote = "Largest signed drift ratio at any plan edge during the record";
      if (record.drift_check) {
        const limit = record.drift_check.limit_pct;
        const drifts = record.levels.flatMap(level => [level.peak_drift_ratio.x.signed * 100, level.peak_drift_ratio.y.signed * 100]);
        const low = Math.min(...drifts), high = Math.max(...drifts);
        if (Math.max(-low, high) >= limit * 0.4) {
          if (high > 0) references.push({ axis: "x", value: limit, label: `Limit ${format(limit, 3)} %`, text: `+${format(limit, 3)} %` });
          if (low < 0) references.push({ axis: "x", value: -limit, label: references.length ? "" : `Limit ${format(limit, 3)} %`, text: `−${format(limit, 3)} %` });
        } else {
          driftNote += ` · the ±${format(limit, 3)} % limit lies beyond this scale`;
        }
      }
      Charts.chart(drift, {
        title: "Peak story drift",
        subtitle: driftNote,
        description: "Peak story drift ratio in percent against height for the X and Y directions.",
        xLabel: "Drift ratio (%)", yLabel: "Story top height (m)", scan: "y", scanLabel: "Height (m)", valueUnit: " %",
        xDigits: 4, yDigits: 1, xZero: true, yZero: true, xGrid: true, tall: true,
        references,
        series: [
          { name: "X direction", markers: true, points: record.levels.map(level => [level.peak_drift_ratio.x.signed * 100, level.z_m]) },
          { name: "Y direction", markers: true, points: record.levels.map(level => [level.peak_drift_ratio.y.signed * 100, level.z_m]) },
        ],
      });
      const top = record.levels[record.levels.length - 1];
      roofChart = Charts.chart(roof, {
        title: "Roof displacement",
        subtitle: "Mass-centre history from the OpenSees Newmark solution · click to move the 3D view to that time",
        description: "Roof displacement in millimetres against time for the X and Y directions.",
        xLabel: "Time (s)", yLabel: "Displacement (mm)", valueUnit: " mm", xDigits: 2, yDigits: 2, yZero: true, xTight: true,
        references: [{ axis: "x", value: record.model.ramp_s, label: "Full load reached", text: `Full load ${format(record.model.ramp_s, 2)} s`, extend: false }],
        series: [
          { name: "X direction", points: record.time_s.map((time, index) => [time, top.history.ux_m[index] * 1000]) },
          { name: "Y direction", points: record.time_s.map((time, index) => [time, top.history.uy_m[index] * 1000]) },
        ],
        onSelect: index => {
          display.value = "history";
          changeDisplay();
          setPlaying(false);
          step = index;
          clock = record.time_s[index];
          render();
        },
      });
    }

    function changeDisplay() {
      transport.hidden = kind() === "static";
      timeInput.disabled = kind() !== "history";
      speedSelect.disabled = kind() !== "history";
      timeInput.closest("[data-history-controls]").hidden = kind() !== "history";
      if (kind() === "mode") modePhase = Math.PI / 2;
      showLoads();
      setPlaying(kind() !== "static" && !reduced);
      render();
    }

    function show(data) {
      record = data;
      prepare();
      view = Viewport.create(host, {
        label: "Interactive 3D frame view. Drag to orbit, scroll to zoom. Story values are listed in the tables below.",
        onFrame: advance,
        isAnimating: () => playing,
        onView: name => {
          for (const button of root.querySelectorAll("[data-view]")) button.setAttribute("aria-pressed", String(button.dataset.view === name));
        },
      });
      for (const mode of record.modes) {
        const option = document.createElement("option");
        option.value = `mode-${mode.mode}`;
        option.textContent = `Mode ${mode.mode} · ${format(mode.period_s, 3)} s · ${mode.direction === "torsion" ? "torsion" : `sway ${mode.direction.toUpperCase()}`}`;
        display.append(option);
      }
      charts();
      if (!view) {
        status.textContent = "";
        transport.hidden = true;
        return;
      }
      const rest = still();
      view.addLines("ghost", { segments: segments(rest, 0), color: rgba("--viewport-ink", 0.16, [0, 0, 0, 1]), width: 1 });
      view.addLines("frame", { segments: segments(rest, 0), color: rgba("--series-1", 1, [0.15, 0.49, 0.88, 1]), width: 2.25, bounded: false });
      view.addPoints("joints", { centers: centres(rest, 0), color: rgba("--series-1", 1, [0.15, 0.49, 0.88, 1]), size: 6, overlay: false, bounded: false });
      arrows();
      const [fx, fy] = record.applied_at_origin;
      view.setHome({ azimuth: Math.atan2(-fy, -fx) * 180 / Math.PI - 55, elevation: 16 }, false);
      view.setView("iso", false);
      timeInput.max = String(record.time_s.length - 1);
      new MutationObserver(() => requestAnimationFrame(recolor)).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      changeDisplay();
    }

    display.addEventListener("change", changeDisplay);
    scaleInput.addEventListener("input", render);
    playButton.addEventListener("click", () => setPlaying(!playing));
    timeInput.addEventListener("input", () => {
      setPlaying(false);
      step = Number(timeInput.value);
      clock = record.time_s[step];
      render();
    });
    for (const button of root.querySelectorAll("[data-view]")) button.addEventListener("click", () => view && view.setView(button.dataset.view));
    root.querySelector('[data-action="fit"]').addEventListener("click", () => view && view.fit(true));
    for (const button of document.querySelectorAll("[data-show-mode]")) {
      button.addEventListener("click", () => {
        display.value = `mode-${button.dataset.showMode}`;
        changeDisplay();
        stage.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
      });
    }

    fetch(root.dataset.frame, { cache: "no-store" }).then(async response => {
      if (!response.ok) throw new Error("The frame analysis record could not be loaded.");
      show(await response.json());
    }).catch(error => {
      status.textContent = error.message || "The frame analysis record could not be loaded.";
    });
  }

  for (const root of document.querySelectorAll("[data-frame]")) start(root);
})();
