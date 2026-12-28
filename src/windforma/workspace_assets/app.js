(function () {
  const root = document.documentElement;
  const shell = document.querySelector(".app-shell");

  function setTheme(name, persist) {
    root.dataset.theme = name;
    if (persist) {
      try { localStorage.setItem("windforma-theme", name); } catch (error) { return; }
    }
  }

  const themeButton = document.querySelector("[data-theme-toggle]");
  function labelTheme() {
    if (themeButton) themeButton.setAttribute("aria-label", root.dataset.theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
  if (themeButton) {
    labelTheme();
    themeButton.addEventListener("click", () => {
      setTheme(root.dataset.theme === "dark" ? "light" : "dark", true);
      labelTheme();
    });
  }
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (event) => {
    let stored = null;
    try { stored = localStorage.getItem("windforma-theme"); } catch (error) { stored = null; }
    if (!stored) {
      setTheme(event.matches ? "dark" : "light", false);
      labelTheme();
    }
  });

  let screenTheme = null;
  function enterPrint() {
    if (screenTheme) return;
    screenTheme = root.dataset.theme;
    root.dataset.theme = "light";
    root.dataset.printing = "";
    const printed = new Date().toLocaleString("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
    for (const item of document.querySelectorAll("[data-printed]")) item.textContent = printed;
    for (const table of document.querySelectorAll("main table")) {
      table.classList.toggle("is-dense", table.offsetWidth > table.parentElement.clientWidth);
    }
  }
  function leavePrint() {
    if (!screenTheme) return;
    root.dataset.theme = screenTheme;
    screenTheme = null;
    delete root.dataset.printing;
    for (const table of document.querySelectorAll("table.is-dense")) table.classList.remove("is-dense");
  }
  window.addEventListener("beforeprint", enterPrint, { capture: true });
  window.addEventListener("afterprint", leavePrint, { capture: true });
  window.matchMedia("print").addEventListener("change", event => { if (!event.matches) leavePrint(); });
  for (const button of document.querySelectorAll("[data-print]")) button.addEventListener("click", () => window.print());

  const sidebarToggle = document.querySelector("[data-sidebar-toggle]");
  const scrim = document.querySelector("[data-sidebar-close]");
  function setSidebar(open) {
    if (!shell || !sidebarToggle) return;
    if (open) shell.dataset.sidebar = "open"; else delete shell.dataset.sidebar;
    sidebarToggle.setAttribute("aria-expanded", String(open));
    sidebarToggle.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
    if (scrim) scrim.hidden = !open;
  }
  if (sidebarToggle) sidebarToggle.addEventListener("click", () => setSidebar(shell.dataset.sidebar !== "open"));
  if (scrim) scrim.addEventListener("click", () => setSidebar(false));

  const current = document.querySelector('.app-nav a[aria-current="page"]');
  if (current && current.scrollIntoView) current.scrollIntoView({ block: "nearest" });

  const engines = document.querySelector("[data-engine-status]");
  if (engines) {
    fetch(engines.dataset.engineStatus, { cache: "no-store" }).then((response) => response.ok ? response.json() : null).then((system) => {
      if (!system) return;
      for (const pill of engines.querySelectorAll("[data-engine]")) {
        const engine = system[pill.dataset.engine];
        if (!engine) continue;
        pill.dataset.state = engine.available ? "ready" : "missing";
        pill.title = engine.summary || "";
        const state = pill.querySelector("[data-engine-state]");
        if (state) state.textContent = engine.available ? "ready" : "not found";
      }
    }).catch(() => {});
  }

  const palette = document.querySelector("[data-command-palette]");
  if (palette && typeof palette.showModal === "function") {
    const input = palette.querySelector("[data-command-input]");
    const list = palette.querySelector("[data-command-results]");
    const empty = palette.querySelector("[data-command-empty]");
    let loaded = false;
    let visible = [];
    let selected = 0;
    let serial = 0;

    function draw() {
      const words = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      visible = [];
      for (const option of list.querySelectorAll("a")) {
        const text = option.textContent.toLowerCase();
        const shown = visible.length < 40 && words.every((word) => text.includes(word));
        option.parentElement.hidden = !shown;
        if (shown) visible.push(option);
      }
      selected = Math.min(selected, Math.max(0, visible.length - 1));
      empty.hidden = visible.length > 0;
      mark();
    }

    function mark() {
      for (const option of list.querySelectorAll("a")) option.setAttribute("aria-selected", String(option === visible[selected]));
      const active = visible[selected];
      if (active) {
        input.setAttribute("aria-activedescendant", active.id);
        active.scrollIntoView({ block: "nearest" });
      } else {
        input.removeAttribute("aria-activedescendant");
      }
    }

    function track(option) {
      option.id = `command-option-${serial++}`;
      option.addEventListener("mousemove", () => {
        const index = visible.indexOf(option);
        if (index >= 0 && selected !== index) { selected = index; mark(); }
      });
    }
    for (const option of list.querySelectorAll("a")) track(option);

    function addCase(entry) {
      if (typeof entry.url !== "string" || !/^\/(?!\/)/.test(entry.url)) return;
      const item = document.createElement("li");
      item.setAttribute("role", "none");
      const option = document.createElement("a");
      option.setAttribute("role", "option");
      option.setAttribute("href", entry.url);
      option.tabIndex = -1;
      const label = document.createElement("strong");
      label.textContent = entry.label;
      const group = document.createElement("span");
      group.textContent = entry.group;
      option.append(label, group);
      item.append(option);
      list.append(item);
      track(option);
    }

    function open() {
      if (palette.open) return;
      input.value = "";
      selected = 0;
      palette.showModal();
      draw();
      input.focus();
      if (!loaded) {
        loaded = true;
        fetch("/cases.json", { cache: "no-store" }).then((response) => response.ok ? response.json() : []).then((cases) => {
          for (const entry of cases) addCase(entry);
          if (palette.open) draw();
        }).catch(() => {});
      }
    }

    for (const trigger of document.querySelectorAll("[data-command-open]")) trigger.addEventListener("click", open);
    const mac = /Mac|iPhone|iPad/.test(navigator.platform || "");
    for (const key of document.querySelectorAll(".command-trigger kbd")) key.textContent = mac ? "⌘ K" : "Ctrl K";
    document.addEventListener("keydown", (event) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.target.isContentEditable;
      if ((event.key === "k" || event.key === "K") && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        open();
      } else if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        open();
      } else if (event.key === "Escape" && shell && shell.dataset.sidebar === "open") {
        setSidebar(false);
      }
    });
    input.addEventListener("input", () => { selected = 0; draw(); });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (visible.length) selected = (selected + (event.key === "ArrowDown" ? 1 : visible.length - 1)) % visible.length;
        mark();
      } else if (event.key === "Enter" && visible[selected]) {
        event.preventDefault();
        visible[selected].click();
      }
    });
    palette.addEventListener("click", (event) => {
      if (event.target === palette) palette.close();
    });
  }

  const activity = document.querySelector("[data-activity]");
  if (activity && !document.querySelector("[data-run-monitor]")) {
    const name = activity.querySelector("[data-activity-name]");
    const note = activity.querySelector("[data-activity-detail]");
    const arc = activity.querySelector(".run-ring-value");
    let timer = null;
    const show = (run, state, text, fraction) => {
      activity.hidden = false;
      activity.href = run.url;
      activity.dataset.state = state;
      activity.toggleAttribute("data-indeterminate", state === "running" && fraction === null);
      arc.style.strokeDasharray = state === "running" && fraction !== null ? `${Math.max(fraction * 100, 0.01)} 100` : "";
      name.textContent = run.name;
      note.textContent = text;
      activity.setAttribute("aria-label", `${run.name} ${text}`);
    };
    const refresh = async () => {
      clearTimeout(timer);
      let wait = 12000;
      try {
        const response = await fetch(activity.dataset.activity, { cache: "no-store" });
        const status = response.ok ? await response.json() : {};
        if (status.active) {
          const run = status.active;
          show(run, "running", run.detail ? `${run.title} · ${run.detail}` : run.title, run.fraction);
          wait = 3000;
        } else if (status.recent) {
          show(status.recent, status.recent.passed ? "done" : "stopped",
            status.recent.passed ? "Finished. Open the results" : "Stopped. Review the run", null);
          wait = 6000;
        } else {
          activity.hidden = true;
        }
      } catch (error) {
        wait = 20000;
      }
      if (!document.hidden) timer = setTimeout(refresh, wait);
    };
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refresh();
    });
    refresh();
  }
  for (const drawings of document.querySelectorAll("[data-drawings]")) {
    const choice = drawings.querySelector("[data-drawing-choice]");
    const sheets = [...drawings.querySelectorAll("[data-drawing]")];
    const show = mark => {
      if (!sheets.some(sheet => sheet.dataset.drawing === mark)) return;
      choice.value = mark;
      for (const sheet of sheets) sheet.hidden = sheet.dataset.drawing !== mark;
    };
    choice.addEventListener("change", () => show(choice.value));
    drawings.addEventListener("click", event => {
      const link = event.target.closest("[data-drawing-open]");
      if (!link) return;
      event.preventDefault();
      show(link.dataset.drawingOpen);
      choice.focus();
    });
    if (location.hash.startsWith("#drawing-")) show(location.hash.slice(9).toUpperCase());
    else show(choice.value);
  }
  for (const form of document.querySelectorAll("form[data-busy]")) {
    form.addEventListener("submit", event => {
      const button = form.querySelector('button[type="submit"]');
      if (!button) return;
      if (button.getAttribute("aria-busy") === "true") {
        event.preventDefault();
        return;
      }
      button.setAttribute("aria-busy", "true");
      button.textContent = form.dataset.busy;
    });
  }
  for (const source of document.querySelectorAll("[data-fill-all]")) {
    source.addEventListener("input", () => {
      const form = source.closest("form");
      if (!form || source.value === "") return;
      for (const field of form.querySelectorAll(`input[name^="${source.dataset.fillAll}"]`)) field.value = source.value;
    });
  }
})();
