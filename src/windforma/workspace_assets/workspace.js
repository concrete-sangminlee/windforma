const runPanel = document.querySelector("[data-progress-url]");

if (runPanel) {
  const message = runPanel.querySelector("[data-run-message]");
  const count = runPanel.querySelector("[data-run-count]");
  const meter = runPanel.querySelector("progress");

  async function updateRun() {
    try {
      const response = await fetch(runPanel.dataset.progressUrl, { cache: "no-store" });
      if (response.status === 404) {
        message.textContent = "The case could not be found.";
        return;
      }
      if (!response.ok) throw new Error("Status unavailable");
      const run = await response.json();
      if (run.state === "finished" || run.state === "failed" || run.state === "idle") {
        meter.hidden = true;
        count.textContent = "";
        message.textContent = run.message || (run.state === "finished" ? "Results are ready." :
          "Run status changed. Refresh the page.");
        if (run.link_label) runPanel.querySelector("a").textContent = run.link_label;
        return;
      }
      if (run.message && run.message !== message.textContent) message.textContent = run.message;
      if (run.iteration !== null) {
        meter.hidden = false;
        meter.max = run.target;
        meter.value = Math.min(run.target, Math.max(meter.value, run.iteration));
        count.textContent = `${meter.value.toLocaleString("en-US")} / ${meter.max.toLocaleString("en-US")} ${run.unit || "iterations"}`;
      }
    } catch {
    }
    setTimeout(updateRun, 2000);
  }

  updateRun();
}
