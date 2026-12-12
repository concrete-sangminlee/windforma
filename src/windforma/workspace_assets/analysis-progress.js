(() => {
  "use strict";

  const sheet = document.querySelector("[data-analysis-sheet]");
  if (!sheet || !sheet.showModal || !window.WindformaRunMonitor) return;
  const panel = sheet.querySelector("[data-run-monitor]");
  let monitor = null;

  for (const form of document.querySelectorAll("form[data-analysis-progress]")) {
    form.addEventListener("submit", event => {
      if (event.defaultPrevented || sheet.open) return;
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      const key = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
      form.elements.progress.value = key;
      panel.dataset.progressUrl = `${form.dataset.analysisProgress}?id=${key}`;
      sheet.showModal();
      monitor = window.WindformaRunMonitor.start(panel, { interval: 400, reload: false, waits: true });
    });
  }
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    if (monitor) monitor.stop();
    if (sheet.open) sheet.close();
    for (const button of document.querySelectorAll('form[data-analysis-progress] button[aria-busy="true"]')) button.removeAttribute("aria-busy");
  });
})();
