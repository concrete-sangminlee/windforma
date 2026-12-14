const setupForm = document.getElementById("time-history-setup");
const motionSource = document.getElementById("motion-source");
const designSpectrum = setupForm.querySelector("[data-design-spectrum]");
const recordInputs = [...setupForm.querySelectorAll("[data-for-records] input, [data-for-records] select")];
const spectrumOnlyInputs = [...setupForm.querySelectorAll("[data-for-spectrum] input")];

function showMotionSource() {
  const spectrumOnly = motionSource.value === "spectrum";
  setupForm.dataset.source = motionSource.value;
  recordInputs.forEach((input) => { input.disabled = spectrumOnly; });
  spectrumOnlyInputs.forEach((input) => { input.disabled = !spectrumOnly; });
  if (spectrumOnly) designSpectrum.open = true;
}

motionSource.addEventListener("change", showMotionSource);
showMotionSource();

const siteFields = setupForm.querySelector("[data-site]");
const siteResult = setupForm.querySelector("[data-site-result]");
const siteInputs = ["site_zone", "site_class", "site_map"].map((name) => setupForm.elements[name]);
const spectrumInputs = ["design_sds", "design_sd1", "design_long_period"].map((name) => setupForm.elements[name]);
let siteRequest = 0;

function rounded(value) {
  return String(Number(value.toPrecision(4)));
}

async function showSite() {
  const [zone, ground] = siteInputs;
  const request = ++siteRequest;
  spectrumInputs.forEach((input) => { input.readOnly = zone.value !== ""; });
  if (!zone.value) {
    siteResult.textContent = "";
    return;
  }
  const clear = (message) => {
    spectrumInputs.forEach((input) => { input.value = ""; });
    siteResult.textContent = message;
  };
  if (!ground.value) {
    clear("Choose the site class to work out SDS and SD1.");
    return;
  }
  const query = new URLSearchParams(siteInputs.filter((input) => input.value !== "").map((input) => [input.name, input.value]));
  let worked;
  try {
    worked = await (await fetch(`${siteFields.dataset.site}?${query}`, {cache: "no-store"})).json();
  } catch {
    worked = {error: "The values could not be shown here. They are worked out when you run the analysis."};
  }
  if (request !== siteRequest) return;
  if (worked.error) {
    clear(worked.error);
    return;
  }
  [worked.sds_g, worked.sd1_g, worked.long_period_s].forEach((value, index) => { spectrumInputs[index].value = value; });
  siteResult.textContent = `S ${rounded(worked.effective_acceleration_g)} g · Fa ${rounded(worked.short_period_factor)} · `
    + `Fv ${rounded(worked.one_second_factor)} → SDS ${rounded(worked.sds_g)} g · SD1 ${rounded(worked.sd1_g)} g · `
    + `TL ${worked.long_period_s} s. The result page shows every step.`;
}

siteInputs.forEach((input) => input.addEventListener("change", showSite));
showSite();
