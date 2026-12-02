const runPanel = document.querySelector("[data-progress-url]");

if (runPanel) {
  const message = runPanel.querySelector("[data-run-message]");
  const count = runPanel.querySelector("[data-run-count]");
  const meter = runPanel.querySelector("progress");

  async function updateRun() {
    try {
      const response = await fetch(runPanel.dataset.progressUrl, { cache: "no-store" });
      if (response.status === 404) {
        message.textContent = "케이스를 찾을 수 없습니다.";
        return;
      }
      if (!response.ok) throw new Error("Status unavailable");
      const run = await response.json();
      if (run.state === "finished" || run.state === "failed" || run.state === "idle") {
        meter.hidden = true;
        count.textContent = "";
        message.textContent = run.message || (run.state === "finished" ? "계산 결과가 준비됐습니다." :
          "실행 상태가 바뀌었습니다. 화면을 새로고침하세요.");
        return;
      }
      if (run.message && run.message !== message.textContent) message.textContent = run.message;
      if (run.iteration !== null) {
        meter.hidden = false;
        meter.max = run.target;
        meter.value = Math.min(run.target, Math.max(meter.value, run.iteration));
        count.textContent = `${meter.value.toLocaleString("ko-KR")} / ${meter.max.toLocaleString("ko-KR")}${run.unit || "회"}`;
      }
    } catch {
      // Keep the last visible value and retry. Refresh also works without JavaScript.
    }
    setTimeout(updateRun, 2000);
  }

  updateRun();
}
