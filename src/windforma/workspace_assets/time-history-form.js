const setupForm = document.getElementById("time-history-setup");
const motionSource = document.getElementById("motion-source");
const designSpectrum = setupForm.querySelector("[data-design-spectrum]");
const recordInputs = [...setupForm.querySelectorAll("[data-for-records] input, [data-for-records] select")];

function showMotionSource() {
  const spectrumOnly = motionSource.value === "spectrum";
  setupForm.dataset.source = motionSource.value;
  recordInputs.forEach((input) => { input.disabled = spectrumOnly; });
  if (spectrumOnly) designSpectrum.open = true;
}

motionSource.addEventListener("change", showMotionSource);
showMotionSource();
