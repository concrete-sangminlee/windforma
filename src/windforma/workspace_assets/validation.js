for (const plot of document.querySelectorAll("[data-validation-plot]")) {
  for (const marker of plot.querySelectorAll("[data-validation-position]")) {
    marker.style.left = `${marker.dataset.validationPosition}%`;
  }
  plot.hidden = false;
}
