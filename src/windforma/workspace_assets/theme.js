(function () {
  var stored = null;
  try { stored = localStorage.getItem("windforma-theme"); } catch (error) { stored = null; }
  var dark = stored ? stored === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  var root = document.documentElement;
  root.dataset.theme = dark ? "dark" : "light";
  window.WindformaTheme = {
    color: function (name, fallback) { return getComputedStyle(root).getPropertyValue(name).trim() || fallback; },
    onChange: function (callback) {
      new MutationObserver(callback).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    },
  };
})();
