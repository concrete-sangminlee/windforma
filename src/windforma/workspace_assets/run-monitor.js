(() => {
  "use strict";

  const number = value => Number(value).toLocaleString("en-US");
  const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const DRAWN = 480;

  function element(name, className, text) {
    const item = document.createElement(name);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
  }

  function duration(seconds) {
    const whole = Math.max(0, Math.round(seconds));
    if (whole < 1) return "under 1 s";
    if (whole < 60) return `${whole} s`;
    const minutes = Math.floor(whole / 60);
    if (minutes < 60) return `${minutes} min ${String(whole % 60).padStart(2, "0")} s`;
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
  }

  function remaining(seconds) {
    if (seconds < 10) return "a few seconds";
    if (seconds < 60) return "under a minute";
    const minutes = Math.round(seconds / 60);
    return minutes < 60 ? `about ${minutes} min` : `about ${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
  }

  function thin(points) {
    if (points.length <= DRAWN) return points;
    const stride = Math.ceil(points.length / DRAWN);
    const kept = points.filter((_, index) => index % stride === 0);
    if (kept[kept.length - 1] !== points[points.length - 1]) kept.push(points[points.length - 1]);
    return kept;
  }

  function start(panel, options = {}) {
    const settings = { interval: 1000, reload: true, waits: false, ...options };
    const find = name => panel.querySelector(`[data-run-${name}]`);
    const ring = find("ring"), percent = find("percent"), message = find("message"), detail = find("count"), link = find("link");
    const steps = find("steps"), metrics = find("metrics"), chartArea = find("charts"), log = find("log");
    const arc = ring.querySelector(".run-ring-value");
    const phase = find("phase");
    const state = { since: 0, series: undefined, residuals: [], forces: [], charts: {}, tiles: new Map(), run: null, received: 0,
      shown: 0, failures: 0, timer: null, clock: null, over: false, busy: false, preview: null };
    delete ring.dataset.state;
    delete panel.dataset.state;
    if (phase) phase.textContent = "Live";

    function showProgress(fraction, text) {
      if (fraction === null || fraction === undefined) {
        ring.dataset.indeterminate = "";
        ring.removeAttribute("aria-valuenow");
        arc.style.strokeDasharray = "";
        percent.textContent = "";
      } else {
        state.shown = Math.max(state.shown, Math.min(1, fraction));
        delete ring.dataset.indeterminate;
        ring.setAttribute("aria-valuenow", String(Math.floor(state.shown * 100)));
        arc.style.strokeDasharray = `${Math.max(state.shown * 100, 0.01)} 100`;
        percent.textContent = `${Math.floor(state.shown * 100)}%`;
      }
      ring.setAttribute("aria-valuetext", text);
    }

    function studyRemaining(run) {
      const finished = run.directions.filter(row => row.state === "done" && row.seconds !== null).map(row => row.seconds);
      const active = run.directions.find(row => row.state === "active");
      const waiting = run.directions.filter(row => row.state === "pending").length;
      if (!active || (waiting && !finished.length)) return null;
      const typical = finished.length ? finished.reduce((sum, value) => sum + value, 0) / finished.length : 0;
      let current = run.remaining_s;
      if (current === null || current === undefined) {
        if (active.seconds >= typical) return null;
        current = typical - active.seconds;
      }
      return current + typical * waiting;
    }

    function describe(run, extra) {
      const parts = [];
      if (run.study) parts.push(`${run.study.done} of ${run.study.total} directions done`);
      const active = run.stages ? run.stages.findIndex(stage => stage.state === "active") : -1;
      if (run.stage === "simpleFoam" && run.iteration) {
        parts.push(`Iteration ${number(run.iteration)} of ${number(run.target)}`);
      } else if (run.count) {
        parts.push(`${run.count.label} ${number(run.count.done)} of ${number(run.count.total)}`);
      } else if (active >= 0 && !run.study) {
        parts.push(`Step ${active + 1} of ${run.stages.length}`);
      }
      const left = run.study ? studyRemaining(run) : run.remaining_s;
      if (left !== null && left !== undefined) parts.push(`${remaining(Math.max(0, left - extra))} left`);
      parts.push(`${duration(run.elapsed_s + extra)} elapsed`);
      return parts.join(" · ");
    }

    function renderList(name, rows) {
      const list = find(name);
      const group = list.closest("[data-run-group]");
      if (!rows || !rows.length) {
        group.hidden = true;
        return;
      }
      const signature = rows.map(row => `${row.key}:${row.state}`).join("|");
      if (list.dataset.signature !== signature) {
        list.dataset.signature = signature;
        list.replaceChildren(...rows.map(row => {
          const item = element("li");
          item.dataset.state = row.state;
          if (row.state === "active") item.setAttribute("aria-current", "step");
          const mark = element("span", "run-stage-mark");
          mark.setAttribute("aria-hidden", "true");
          const words = { done: "done", active: "in progress", pending: "waiting" }[row.state];
          item.append(mark, element("span", "run-stage-label", row.label), element("span", "visually-hidden", `, ${words}`),
            element("span", "run-stage-time"));
          return item;
        }));
      }
      rows.forEach((row, index) => {
        const time = list.children[index].lastElementChild;
        time.textContent = row.seconds === null || row.seconds === undefined ? "" : duration(row.seconds);
        if (row.state === "active") time.dataset.base = String(row.seconds);
        else delete time.dataset.base;
      });
      group.hidden = false;
      steps.hidden = false;
      panel.dataset.layout = "steps";
    }

    function tile(key, label, value, note) {
      let entry = state.tiles.get(key);
      if (!entry) {
        const box = element("div");
        const term = element("dt", "", label);
        const figure = element("dd");
        const amount = element("span");
        const remark = element("small");
        figure.append(amount, remark);
        box.append(term, figure);
        metrics.append(box);
        metrics.hidden = false;
        entry = { amount, remark };
        state.tiles.set(key, entry);
      }
      if (entry.amount.textContent !== value) entry.amount.textContent = value;
      if (entry.remark.textContent !== note) entry.remark.textContent = note;
    }

    function plot(key, spec, series) {
      if (!window.WindformaCharts || series[0].points.length < 2) return;
      const host = chartArea.querySelector(`[data-run-chart="${key}"]`);
      if (state.charts[key]) {
        state.charts[key].update(series);
        return;
      }
      host.hidden = false;
      chartArea.hidden = false;
      state.charts[key] = window.WindformaCharts.chart(host, { ...spec, series,
        tableNote: "A sample of the points is listed while the run is live." });
    }

    function showSolver(run) {
      if (!run.residuals) return;
      const before = state.since;
      for (const row of run.residuals.rows) if (row[0] > before) {
        state.residuals.push(row);
        state.since = row[0];
      }
      for (const row of run.force ? run.force.rows : []) if (row[0] > before) state.forces.push(row);
      if (!state.residuals.length) return;
      const latest = state.residuals[state.residuals.length - 1];
      tile("iteration", "Iteration", number(latest[0]), `of ${number(run.target)}`);
      tile("pressure", "Pressure residual", latest[2].toExponential(1), "this iteration");
      const rows = thin(state.residuals);
      plot("residuals", { title: "Residuals", subtitle: "Falling lines mean the flow solution is settling", xLabel: "Iteration",
        yLabel: "Initial residual", yScale: "log", yFormat: value => value.toExponential(2), xDigits: 0, xTight: true,
        description: "Residuals of velocity, pressure and turbulence at each solver iteration, on a logarithmic axis" },
        run.residuals.labels.map((name, index) => ({ name, points: rows.map(row => [row[0], row[index + 1]]) })));
      if (!state.forces.length) return;
      const force = state.forces[state.forces.length - 1][1];
      tile("force", run.force.label, number(Number(force.toPrecision(4))), run.force.unit);
      plot("force", { title: run.force.label, subtitle: "Levels off as the solution settles. The scale follows the latest iterations.",
        xLabel: "Iteration", yLabel: `Force (${run.force.unit})`, valueUnit: ` ${run.force.unit}`, xDigits: 0, yDigits: 1, xTight: true,
        yTick: value => Math.abs(value) >= 10000 ? compact.format(value) : number(Number(value.toPrecision(4))),
        yFocus: 0.6, yMinSpan: 0.1,
        description: "Along-wind force on the building at each solver iteration" },
        [{ name: run.force.label, points: thin(state.forces) }]);
    }

    function showMesh(run) {
      if (!run.mesh) return;
      tile("cells", "Mesh cells", number(run.mesh.cells), run.mesh.phase || "");
      if (run.operation !== "mesh" && !state.charts.cells) return;
      plot("cells", { title: "Mesh cells", subtitle: "Cell count after each meshing pass", xLabel: "Meshing pass", yLabel: "Cells",
        xDigits: 0, yDigits: 0, xTight: true, yTick: compact.format, yFormat: number,
        description: "Number of mesh cells after each meshing pass" },
        [{ name: "Cells", step: true, points: run.mesh.history.map((count, index) => [index + 1, count]) }]);
    }

    function showPreview(run) {
      if (!run.preview || run.preview.iteration === state.preview) return;
      state.preview = run.preview.iteration;
      document.dispatchEvent(new CustomEvent("windforma:surface-preview", { detail: { iteration: state.preview } }));
    }

    function showLog(run) {
      if (!run.log || !run.log.lines.length) return;
      const text = run.log.lines.join("\n");
      const output = log.querySelector("pre");
      if (output.textContent !== text) output.textContent = text;
      find("log-name").textContent = `· ${run.log.name}`;
      log.hidden = false;
    }

    function tick() {
      if (!state.run || state.over) return;
      const extra = (performance.now() - state.received) / 1000;
      detail.textContent = state.failures > 1 ? "Connection to the workspace was lost. Trying again."
        : describe(state.run, extra);
      for (const time of steps.querySelectorAll("[data-base]")) time.textContent = duration(Number(time.dataset.base) + extra);
    }

    function apply(run) {
      if (state.series !== undefined && run.series !== state.series) {
        state.over = true;
        location.reload();
        return;
      }
      state.series = run.series;
      state.run = run;
      state.received = performance.now();
      if (run.message && run.message !== message.textContent) message.textContent = run.message;
      renderList("directions", run.directions);
      renderList("stages", run.stages);
      showSolver(run);
      showMesh(run);
      showLog(run);
      showPreview(run);
      showProgress(run.progress, run.message || "Running");
      tick();
    }

    function finish(run) {
      state.over = true;
      clearInterval(state.clock);
      for (const time of steps.querySelectorAll("[data-base]")) delete time.dataset.base;
      delete ring.dataset.indeterminate;
      percent.textContent = "";
      if (run.link_label && link) link.textContent = run.link_label;
      if (run.state === "finished") {
        for (const item of steps.querySelectorAll("li")) {
          item.dataset.state = "done";
          item.removeAttribute("aria-current");
          item.querySelector(".visually-hidden").textContent = ", done";
        }
        if (phase) phase.textContent = "Finished";
        ring.dataset.state = "done";
        panel.dataset.state = "done";
        ring.setAttribute("aria-valuenow", "100");
        ring.setAttribute("aria-valuetext", "Finished");
        message.textContent = run.message || "Results are ready";
        detail.textContent = "Opening the results";
        const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (settings.reload) setTimeout(() => location.reload(), still ? 0 : 900);
        return;
      }
      if (state.preview !== null) document.dispatchEvent(new CustomEvent("windforma:surface-preview", { detail: { stopped: true } }));
      for (const item of steps.querySelectorAll('li[data-state="active"]')) {
        item.dataset.state = "stopped";
        item.querySelector(".visually-hidden").textContent = ", stopped here";
      }
      if (phase) phase.textContent = "Stopped";
      ring.dataset.state = "stopped";
      panel.dataset.state = "stopped";
      ring.removeAttribute("aria-valuenow");
      ring.setAttribute("aria-valuetext", "Stopped");
      message.textContent = run.message || "Run status changed. Refresh the page.";
      detail.textContent = "";
    }

    async function poll() {
      state.busy = true;
      const request = new AbortController();
      const deadline = setTimeout(() => request.abort(), 20000);
      let wait = document.hidden ? 5000 : settings.interval;
      try {
        const url = new URL(panel.dataset.progressUrl, location.href);
        url.searchParams.set("since", String(state.since));
        const response = await fetch(url, { cache: "no-store", signal: request.signal });
        if (response.status === 404) {
          finish({ state: "missing", message: "The case could not be found." });
          return;
        }
        if (!response.ok) throw new Error("Status unavailable");
        const run = await response.json();
        state.failures = 0;
        if (run.state === "running") {
          apply(run);
        } else if (!settings.waits || run.state === "finished") {
          finish(run);
          return;
        }
      } catch (error) {
        state.failures += 1;
        wait = 4000;
        tick();
      } finally {
        clearTimeout(deadline);
        state.busy = false;
      }
      if (!state.over) state.timer = setTimeout(poll, wait);
    }

    state.clock = setInterval(tick, 1000);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden || state.over || state.busy) return;
      clearTimeout(state.timer);
      poll();
    });
    poll();
    return {
      stop() {
        state.over = true;
        clearTimeout(state.timer);
        clearInterval(state.clock);
      },
    };
  }

  window.WindformaRunMonitor = { start };
  const live = document.querySelector("[data-run-monitor]:not([data-run-manual])");
  if (live) start(live);
})();
