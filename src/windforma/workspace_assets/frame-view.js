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
    const caption = root.querySelector("[data-frame-caption]");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let record, geometry, view, loadLabel, stored;
    const timeCharts = [];
    const GRAVITY = 9.80665;
    let playing = false, clock = 0, lastFrame = 0, step = 0, modePhase = Math.PI / 2, chosen = false, furthest = 0;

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
      const roof = record.levels[record.levels.length - 1].history;
      let reach = -1;
      if (roof) roof.ux_m.forEach((ux, index) => {
        const size = Math.hypot(ux, roof.uy_m[index]);
        if (size > reach) {
          reach = size;
          furthest = index;
        }
      });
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
    const staticMotion = () => record.levels.map(level => level.static ? [level.static.ux_m, level.static.uy_m, level.static.rz_rad] : [0, 0, 0]);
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
      const extreme = step === furthest ? ", when the roof is furthest from rest" : "";
      const instant = kind() === "history" ? ` at ${record.time_s[step].toFixed(2)} s${extreme}` : "";
      caption.textContent = `${display.selectedOptions[0].textContent}${instant} · ${shown}`;
      if (kind() === "history") {
        const time = record.time_s[step];
        timeInput.value = String(step);
        timeOutput.textContent = `${time.toFixed(2)} s`;
        for (const chart of timeCharts) chart.setCursor(time);
      } else {
        for (const chart of timeCharts) chart.setCursor(null);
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
        step = Math.min(record.time_s.length - 1, Math.round(clock / stored));
      } else {
        modePhase += elapsed * 2 * Math.PI / 2.4;
      }
      render();
      return true;
    }

    function arrows() {
      if (!record.loads) return;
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
      if (!record.time_s) return;
      const drift = root.querySelector('[data-chart="drift"]');
      const roof = root.querySelector('[data-chart="roof"]');
      const references = [];
      const envelope = Boolean(record.excitation);
      const driftOf = (level, axis) => (envelope ? Math.abs(level.peak_drift_ratio[axis].signed) : level.peak_drift_ratio[axis].signed) * 100;
      let driftNote = envelope ? "Largest drift ratio at any plan edge during the record, as a magnitude"
        : "Largest signed drift ratio at any plan edge during the record";
      if (record.drift_check) {
        const limit = record.drift_check.limit_pct;
        const drifts = record.levels.flatMap(level => [driftOf(level, "x"), driftOf(level, "y")]);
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
          { name: "X direction", markers: true, points: record.levels.map(level => [driftOf(level, "x"), level.z_m]) },
          { name: "Y direction", markers: true, points: record.levels.map(level => [driftOf(level, "y"), level.z_m]) },
        ],
      });
      const top = record.levels[record.levels.length - 1];
      const excitation = record.excitation;
      const onSelect = index => {
        display.value = "history";
        changeDisplay();
        setPlaying(false);
        chosen = true;
        step = index;
        clock = record.time_s[index];
        render();
      };
      const pairs = (values, factor) => record.time_s.map((time, index) => [time, values[index] * factor]);
      const directions = (source, factor, pick = values => values) => ["x", "y"].filter(axis => source[axis])
        .map(axis => ({ name: `${axis.toUpperCase()} direction`, points: pairs(pick(source[axis]), factor) }));
      const history = (name, spec) => {
        const host = document.querySelector(`[data-chart="${name}"]`);
        if (host) timeCharts.push(Charts.chart(host, { xLabel: "Time (s)", xDigits: 2, yDigits: 3, yZero: true, xTight: true, onSelect, ...spec }));
      };
      const ground = excitation && excitation.type === "ground_motion";
      timeCharts.push(Charts.chart(roof, {
        title: "Roof displacement",
        subtitle: `Mass-centre history from the OpenSees Newmark solution${ground ? ", relative to the ground" : ""}`,
        hint: "click to move the 3D view to that time",
        description: "Roof displacement in millimetres against time for the X and Y directions.",
        xLabel: "Time (s)", yLabel: "Displacement (mm)", valueUnit: " mm", xDigits: 2, yDigits: 2, yZero: true, xTight: true,
        references: excitation ? [] : [{ axis: "x", value: record.model.ramp_s, label: "Full load reached", text: `Full load ${format(record.model.ramp_s, 2)} s`, extend: false }],
        series: [
          { name: "X direction", points: pairs(top.history.ux_m, 1000) },
          { name: "Y direction", points: pairs(top.history.uy_m, 1000) },
        ],
        onSelect,
      }));
      if (!excitation) return;
      if (ground) {
        history("excitation", {
          title: "Ground acceleration", subtitle: "The scaled record that shakes the base of the frame",
          description: "Ground acceleration in g against time for each shaken direction.",
          yLabel: "Acceleration (g)", valueUnit: " g", series: directions(record.ground_acceleration_m_s2, 1 / GRAVITY),
        });
      } else {
        history("excitation", {
          title: "Wind speed", subtitle: "Every story load is multiplied by the squared ratio of this speed to its mean",
          description: "Along-wind speed in metres per second against time.",
          yLabel: "Wind speed (m/s)", valueUnit: " m/s", yDigits: 2, yZero: false,
          references: [{ axis: "y", value: excitation.mean_speed_m_s, label: "Record mean", text: `Mean ${format(excitation.mean_speed_m_s, 1)} m/s` }],
          series: [{ name: "Along-wind speed", points: pairs(record.load_factor.map(Math.sqrt), excitation.mean_speed_m_s) }],
        });
      }
      history("shear", {
        title: "Base shear", subtitle: "Total horizontal force carried by the first-story columns",
        description: "Base shear in kilonewtons against time for the X and Y directions.",
        yLabel: "Base shear (kN)", valueUnit: " kN", yDigits: 0, series: directions(record.base_shear_n, 0.001, values => values.history),
      });
      history("acceleration", ground ? {
        title: "Roof acceleration", subtitle: "Absolute acceleration felt by the roof: ground motion plus structural response",
        description: "Absolute roof acceleration in g against time for the X and Y directions.",
        yLabel: "Acceleration (g)", valueUnit: " g", series: directions(record.roof_acceleration_m_s2, 1 / GRAVITY),
      } : {
        title: "Roof acceleration", subtitle: "The motion occupants feel; comfort criteria limit its peak",
        description: "Roof acceleration in milli-g against time for the X and Y directions.",
        yLabel: "Acceleration (milli-g)", valueUnit: " milli-g", yDigits: 2, series: directions(record.roof_acceleration_m_s2, 1000 / GRAVITY),
      });
      const spectrumHost = document.querySelector('[data-chart="spectrum"]');
      if (spectrumHost && record.response_spectrum) {
        const spectrum = record.response_spectrum;
        const first = record.modes[0];
        Charts.chart(spectrumHost, {
          title: "Response spectrum of the record",
          subtitle: `Peak pseudo-acceleration of a simple oscillator at ${format(spectrum.damping_ratio * 100, 1)} % damping, for every natural period`,
          description: "Pseudo-acceleration response spectrum in g against period for each shaken direction.",
          xLabel: "Period (s)", yLabel: "Pseudo-acceleration (g)", valueUnit: " g", xDigits: 2, yDigits: 3, yZero: true, xTight: true,
          references: [{ axis: "x", value: first.period_s, label: "First mode of this frame", text: `T1 ${format(first.period_s, 2)} s`, extend: false }],
          series: ["x", "y"].filter(axis => spectrum.pseudo_acceleration_m_s2[axis]).map(axis => ({ name: `${axis.toUpperCase()} direction`,
            points: spectrum.period_s.map((period, index) => [period, spectrum.pseudo_acceleration_m_s2[axis][index] / GRAVITY]) })),
        });
      }
      const scalingHost = document.querySelector('[data-chart="scaling"]');
      if (scalingHost && record.spectrum_scaling) {
        const scaling = record.spectrum_scaling;
        const level = scaling.target.required_ratio;
        const [low, high] = scaling.period_range_s;
        const curve = (values, factor) => scaling.period_s.map((period, index) => [period, values[index] * factor / GRAVITY]);
        Charts.chart(scalingHost, {
          title: "Scaled record against the design spectrum",
          subtitle: `Both at ${format(scaling.target.damping_ratio * 100, 1)} % damping · scale factor ${format(scaling.factor, 3)} · closest at ${format(scaling.controlling_period_s, 2)} s`,
          description: "Pseudo-acceleration spectrum of the scaled record and the required design level in g against period, with the scaling period range marked.",
          xLabel: "Period (s)", yLabel: "Pseudo-acceleration (g)", valueUnit: " g", xDigits: 2, yDigits: 3, yZero: true, xTight: true,
          references: [
            { axis: "x", value: low, label: "Scaling period range", text: `From ${format(low, 2)} s`, extend: false },
            { axis: "x", value: high, text: `to ${format(high, 2)} s`, extend: false },
          ],
          series: [
            { name: scaling.combination === "srss" ? "Scaled record, X and Y combined" : "Scaled record",
              points: curve(scaling.record_pseudo_acceleration_m_s2, 1) },
            { name: level === 1 ? "Design spectrum" : `Required level, ${format(level * 100, 1)} % of the design spectrum`, dash: true,
              points: curve(scaling.target_pseudo_acceleration_m_s2, level) },
          ],
        });
      }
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
      stored = record.stored_step_s || record.time_step_s;
      prepare();
      view = Viewport.create(host, {
        label: "Interactive 3D frame view. Drag to orbit, scroll to zoom. Story values are listed in the tables below.",
        onFrame: advance,
        isAnimating: () => playing,
        onPrint: () => {
          setPlaying(false);
          if (kind() === "history" && !chosen) {
            step = furthest;
            clock = record.time_s[step];
          }
          if (kind() === "mode") modePhase = Math.PI / 2;
          recolor();
          render();
        },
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
      const [fx, fy] = record.applied_at_origin || [-1, -1];
      view.setHome({ azimuth: Math.atan2(-fy, -fx) * 180 / Math.PI - 55, elevation: 16 }, false);
      view.setView("iso", false);
      if (record.time_s) timeInput.max = String(record.time_s.length - 1);
      new MutationObserver(() => requestAnimationFrame(recolor)).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      changeDisplay();
    }

    display.addEventListener("change", changeDisplay);
    scaleInput.addEventListener("input", render);
    playButton.addEventListener("click", () => {
      chosen = playing;
      setPlaying(!playing);
    });
    timeInput.addEventListener("input", () => {
      setPlaying(false);
      chosen = true;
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
