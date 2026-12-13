(() => {
  "use strict";

  const SVG = "http://www.w3.org/2000/svg";
  let clips = 0;
  const format = (value, digits = 3) => Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });

  function node(name, attributes = {}, text) {
    const item = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
    if (text !== undefined) item.textContent = text;
    return item;
  }
  function element(name, className, text) {
    const item = document.createElement(name);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
  }

  function ticks(low, high, target) {
    const span = high - low || 1;
    const raw = span / Math.max(target, 1);
    const power = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(scale => scale * power).find(value => value >= raw) || 10 * power;
    const out = [];
    for (let value = Math.ceil(low / step - 1e-9) * step; value <= high + step * 1e-9; value += step) {
      out.push(Math.abs(value) < step * 1e-9 ? 0 : Number(value.toPrecision(12)));
    }
    return out;
  }

  function extent(series, axis, references, includeZero, scale = value => value) {
    let low = Infinity, high = -Infinity;
    for (const item of series) for (const point of item.points) {
      const value = scale(point[axis]);
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
    for (const reference of references) if ((reference.axis === "x" ? 0 : 1) === axis && reference.extend !== false) {
      low = Math.min(low, reference.value);
      high = Math.max(high, reference.value);
    }
    if (includeZero) {
      low = Math.min(low, 0);
      high = Math.max(high, 0);
    }
    if (!(high > low)) {
      const pad = Math.abs(low) * 0.1 || 1;
      return [low - pad, high + pad];
    }
    return [low, high];
  }

  function chart(host, spec) {
    const references = spec.references || [];
    const scan = spec.scan === "y" ? 1 : 0;
    const digits = { x: spec.xDigits ?? 3, y: spec.yDigits ?? 3 };
    host.classList.add("chart");
    const head = element("div", "chart-head");
    const titles = element("div");
    titles.append(element("h3", "", spec.title));
    if (spec.subtitle) {
      const subtitle = element("p", "", spec.subtitle);
      if (spec.hint) subtitle.append(element("span", "screen-only", ` · ${spec.hint}`));
      titles.append(subtitle);
    }
    head.append(titles);
    if (spec.series.length > 1 || references.length) {
      const legend = element("ul", "chart-legend");
      if (spec.mutedLabel && spec.series.some(item => item.muted)) {
        const row = element("li");
        const swatch = element("i");
        swatch.dataset.muted = "";
        row.append(swatch, document.createTextNode(spec.mutedLabel));
        legend.append(row);
      }
      spec.series.forEach((item, index) => {
        if (item.muted) return;
        const row = element("li");
        const swatch = element("i");
        swatch.dataset.series = String(item.slot || index + 1);
        if (item.dash) swatch.dataset.dash = "";
        if (item.marks) swatch.dataset.mark = "";
        row.append(swatch, document.createTextNode(item.name));
        legend.append(row);
      });
      for (const reference of references) {
        if (!reference.label) continue;
        const row = element("li");
        const swatch = element("i");
        swatch.dataset.reference = "";
        row.append(swatch, document.createTextNode(reference.label));
        legend.append(row);
      }
      head.append(legend);
    }
    const plot = element("div", `chart-plot${spec.tall ? " is-tall" : ""}`);
    const svg = node("svg", { role: "img", "aria-label": spec.description || spec.title });
    const tooltip = element("div", "chart-tooltip");
    tooltip.hidden = true;
    plot.append(svg, tooltip);
    host.replaceChildren(head, plot);
    const decades = spec.yScale === "log";
    const scaleY = value => decades ? Math.log10(Math.max(value, 1e-14)) : value;
    const labelY = value => decades ? `1e${value}` : spec.yTick ? spec.yTick(value) : format(value, digits.y);
    const valueY = value => spec.yFormat ? spec.yFormat(value) : format(value, scan ? digits.x : digits.y);
    let values = spec.table === false ? null : table(spec, digits, valueY);
    if (values) host.append(values);

    let frame = null;
    let cursorValue = null;
    let hoverIndex = null;
    let pointer = null;
    let xDomain, yDomain, yDecades;
    const clip = spec.yFocus ? `chart-clip-${clips += 1}` : null;
    function measure() {
      const xRange = extent(spec.series, 0, references, spec.xZero);
      const recent = !spec.yFocus ? spec.series : spec.series.map(item => ({
        points: item.points.length < 40 ? item.points : item.points.slice(Math.floor(item.points.length * (1 - spec.yFocus))) }));
      const yRange = extent(recent, 1, references, spec.yZero, scaleY);
      const least = (spec.yMinSpan || 0) * Math.max(Math.abs(yRange[0]), Math.abs(yRange[1]));
      if (yRange[1] - yRange[0] < least) {
        const middle = (yRange[0] + yRange[1]) / 2;
        yRange[0] = middle - least / 2;
        yRange[1] = middle + least / 2;
      }
      const pad = (range, tight) => {
        if (tight) return range;
        const margin = (range[1] - range[0]) * 0.06;
        return [range[0] - margin, range[1] + margin];
      };
      xDomain = pad(xRange, spec.xTight);
      yDomain = decades ? [Math.floor(yRange[0] + 1e-9), Math.max(Math.floor(yRange[0] + 1e-9) + 1, Math.ceil(yRange[1] - 1e-9))]
        : pad(yRange, spec.yTight);
      yDecades = yDomain;
    }
    function decadeRows(rows) {
      const span = yDecades[1] - yDecades[0];
      const stride = Math.max(1, Math.ceil(span / Math.max(2, rows)));
      yDomain = [yDecades[0] - (stride - span % stride) % stride, yDecades[1]];
      return Array.from({ length: Math.round((yDomain[1] - yDomain[0]) / stride) + 1 }, (_, index) => yDomain[0] + index * stride);
    }
    measure();

    function draw() {
      const width = plot.clientWidth, height = plot.clientHeight;
      if (!width || !height) return;
      const margin = { left: 52, right: 14, top: 10, bottom: 36 };
      const inner = { width: Math.max(10, width - margin.left - margin.right), height: Math.max(10, height - margin.top - margin.bottom) };
      const rows = decades ? decadeRows(Math.floor(inner.height / 36))
        : ticks(yDomain[0], yDomain[1], Math.max(3, Math.floor(inner.height / 44)));
      const sx = value => margin.left + (value - xDomain[0]) / (xDomain[1] - xDomain[0]) * inner.width;
      const sy = value => margin.top + inner.height - (value - yDomain[0]) / (yDomain[1] - yDomain[0]) * inner.height;
      frame = { width, height, margin, inner, sx, sy };
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      const items = [];
      if (clip) {
        const window = node("clipPath", { id: clip });
        window.append(node("rect", { x: margin.left, y: margin.top, width: inner.width, height: inner.height }));
        items.push(window);
      }
      for (const value of rows) {
        const y = sy(value);
        items.push(node("line", { class: value === 0 && !decades ? "zero" : "grid", x1: margin.left, x2: margin.left + inner.width, y1: y, y2: y }));
        items.push(node("text", { x: margin.left - 8, y: y + 4, "text-anchor": "end" }, labelY(value)));
      }
      for (const value of ticks(xDomain[0], xDomain[1], Math.max(2, Math.floor(inner.width / 80)))) {
        const x = sx(value);
        if (spec.xGrid) items.push(node("line", { class: value === 0 ? "zero" : "grid", x1: x, x2: x, y1: margin.top, y2: margin.top + inner.height }));
        items.push(node("text", { x, y: margin.top + inner.height + 16, "text-anchor": "middle" }, format(value, digits.x)));
      }
      items.push(node("line", { class: "axis", x1: margin.left, x2: margin.left + inner.width, y1: margin.top + inner.height, y2: margin.top + inner.height }));
      items.push(node("text", { class: "axis-title", x: margin.left + inner.width / 2, y: height - 4, "text-anchor": "middle" }, spec.xLabel));
      items.push(node("text", { class: "axis-title", x: 12, y: margin.top + inner.height / 2, "text-anchor": "middle",
        transform: `rotate(-90 12 ${margin.top + inner.height / 2})` }, spec.yLabel));
      for (const reference of references) {
        if (reference.axis === "x") {
          const x = sx(reference.value);
          if (x < margin.left - 1 || x > margin.left + inner.width + 1) continue;
          items.push(node("line", { class: "reference", x1: x, x2: x, y1: margin.top, y2: margin.top + inner.height }));
          const anchor = x > margin.left + inner.width - 90 ? "end" : "start";
          items.push(node("text", { class: "reference-label", x: x + (anchor === "end" ? -6 : 6), y: margin.top + 11, "text-anchor": anchor },
            reference.text || reference.label));
        } else {
          const y = sy(reference.value);
          if (y < margin.top - 1 || y > margin.top + inner.height + 1) continue;
          items.push(node("line", { class: "reference", x1: margin.left, x2: margin.left + inner.width, y1: y, y2: y }));
          items.push(node("text", { class: "reference-label", x: margin.left + inner.width - 4, y: y - 5, "text-anchor": "end" },
            reference.text || reference.label));
        }
      }
      spec.series.forEach((item, index) => {
        const slot = String(item.slot || index + 1);
        if (item.marks) {
          for (const point of item.points) {
            items.push(node("circle", { class: "marker", "data-series": slot, cx: sx(point[0]), cy: sy(scaleY(point[1])), r: point[2].radius || 4 }));
          }
          return;
        }
        const path = item.points.map((point, i) => {
          const x = sx(point[0]).toFixed(1), y = sy(scaleY(point[1])).toFixed(1);
          return i ? (item.step ? `H${x}V${y}` : `L${x} ${y}`) : `M${x} ${y}`;
        }).join("");
        if (item.area && item.points.length > 1) {
          const base = (margin.top + inner.height).toFixed(1);
          items.push(node("path", { class: "area", "data-series": slot,
            d: `${path}V${base}H${sx(item.points[0][0]).toFixed(1)}Z` }));
        }
        const line = node("path", { class: item.muted ? "series muted" : "series", d: path, "data-series": slot });
        if (clip) line.setAttribute("clip-path", `url(#${clip})`);
        if (item.dash) line.setAttribute("data-dash", "");
        items.push(line);
        if (item.markers) {
          for (const point of item.points) items.push(node("circle", { class: "marker", "data-series": slot, cx: sx(point[0]), cy: sy(scaleY(point[1])), r: 4 }));
        }
      });
      const cursor = node("line", { class: "cursor", visibility: "hidden" });
      const crosshair = node("line", { class: "crosshair", visibility: "hidden" });
      const dots = spec.series.map((item, index) => node("circle", { class: item.muted ? "marker muted" : "marker",
        "data-series": String(item.slot || index + 1), r: item.muted ? 3 : 5, visibility: "hidden" }));
      items.push(crosshair, cursor, ...dots);
      svg.replaceChildren(...items);
      frame.cursor = cursor;
      frame.crosshair = crosshair;
      frame.dots = dots;
      placeCursor();
    }

    function placeLine(line, value) {
      const { margin, inner, sx, sy } = frame;
      if (value === null || value === undefined) {
        line.setAttribute("visibility", "hidden");
        return;
      }
      if (scan === 0) {
        const x = sx(value);
        for (const [key, amount] of [["x1", x], ["x2", x], ["y1", margin.top], ["y2", margin.top + inner.height]]) line.setAttribute(key, amount);
      } else {
        const y = sy(value);
        for (const [key, amount] of [["y1", y], ["y2", y], ["x1", margin.left], ["x2", margin.left + inner.width]]) line.setAttribute(key, amount);
      }
      line.setAttribute("visibility", "visible");
    }
    function placeCursor() {
      if (frame) placeLine(frame.cursor, cursorValue);
    }

    function markAt(px, py) {
      let best = null, distance = 14;
      for (const item of spec.series) {
        if (!item.marks) continue;
        for (const point of item.points) {
          const gap = Math.hypot(frame.sx(point[0]) - px, frame.sy(scaleY(point[1])) - py) - (point[2].radius || 4);
          if (gap < distance) { distance = gap; best = point; }
        }
      }
      return best;
    }

    function place(px, py, bounds) {
      tooltip.hidden = false;
      const width = tooltip.offsetWidth, height = tooltip.offsetHeight;
      let x = px + 14, y = py - height - 10;
      if (x + width > bounds.width - 4) x = px - width - 14;
      if (y < 4) y = py + 14;
      tooltip.style.transform = `translate(${Math.max(4, x)}px, ${y}px)`;
    }

    function nearest(value) {
      const points = spec.series[0].points;
      let best = 0, distance = Infinity;
      for (let i = 0; i < points.length; i++) {
        const gap = Math.abs(points[i][scan] - value);
        if (gap < distance) { distance = gap; best = i; }
      }
      return best;
    }

    function hover(event) {
      if (!frame) return;
      const bounds = plot.getBoundingClientRect();
      const px = event.clientX - bounds.left, py = event.clientY - bounds.top;
      const { margin, inner, sx, sy } = frame;
      if (px < margin.left - 6 || px > margin.left + inner.width + 6 || py < margin.top - 6 || py > margin.top + inner.height + 6) {
        leave();
        return;
      }
      const mark = markAt(px, py);
      if (mark) {
        hoverIndex = null;
        frame.crosshair.setAttribute("visibility", "hidden");
        for (const dot of frame.dots) dot.setAttribute("visibility", "hidden");
        const list = element("ul");
        for (const [label, amount] of mark[2].rows) {
          const row = element("li", "is-plain");
          row.append(element("span", "", label), element("b", "", amount));
          list.append(row);
        }
        tooltip.replaceChildren(element("strong", "", mark[2].title), list);
        place(px, py, bounds);
        return;
      }
      const value = scan === 0 ? xDomain[0] + (px - margin.left) / inner.width * (xDomain[1] - xDomain[0])
        : yDomain[0] + (margin.top + inner.height - py) / inner.height * (yDomain[1] - yDomain[0]);
      const index = nearest(value);
      hoverIndex = index;
      pointer = { clientX: event.clientX, clientY: event.clientY };
      const anchor = spec.series[0].points[index];
      placeLine(frame.crosshair, anchor[scan]);
      const heading = element("strong", "", `${spec.scanLabel || (scan ? spec.yLabel : spec.xLabel)} ${format(anchor[scan], scan ? digits.y : digits.x)}`);
      const list = element("ul");
      spec.series.forEach((item, order) => {
        if (item.marks) return;
        const point = item.points[Math.min(index, item.points.length - 1)];
        frame.dots[order].setAttribute("cx", sx(point[0]));
        frame.dots[order].setAttribute("cy", sy(scaleY(point[1])));
        frame.dots[order].setAttribute("visibility", "visible");
        if (item.muted) return;
        const row = element("li");
        const swatch = element("i");
        swatch.dataset.series = String(item.slot || order + 1);
        row.append(swatch, element("span", "", item.name), element("b", "", `${valueY(point[1 - scan])}${spec.valueUnit || ""}`));
        list.append(row);
      });
      tooltip.replaceChildren(heading, list);
      place(px, py, bounds);
      if (spec.onHover) spec.onHover(index, anchor);
    }
    function leave() {
      if (!frame) return;
      hoverIndex = null;
      pointer = null;
      tooltip.hidden = true;
      frame.crosshair.setAttribute("visibility", "hidden");
      for (const dot of frame.dots) dot.setAttribute("visibility", "hidden");
      if (spec.onHover) spec.onHover(null, null);
    }
    plot.addEventListener("pointermove", hover);
    plot.addEventListener("pointerleave", leave);
    plot.addEventListener("click", () => {
      if (spec.onSelect && hoverIndex !== null) spec.onSelect(hoverIndex, spec.series[0].points[hoverIndex]);
    });
    new ResizeObserver(draw).observe(plot);
    window.addEventListener("beforeprint", draw);
    window.addEventListener("afterprint", draw);
    draw();
    return {
      setCursor(value) {
        cursorValue = value;
        placeCursor();
      },
      update(series) {
        spec.series = series;
        measure();
        draw();
        if (pointer) hover(pointer);
        if (!values) return;
        const fresh = table(spec, digits, valueY);
        fresh.open = values.open;
        values.replaceWith(fresh);
        values = fresh;
      },
    };
  }

  function table(spec, digits, valueY) {
    const details = element("details", "chart-table");
    details.append(element("summary", "", "Show values as a table"));
    const scroll = element("div", "table-scroll");
    scroll.tabIndex = 0;
    scroll.setAttribute("role", "region");
    scroll.setAttribute("aria-label", `${spec.title} values`);
    const grid = element("table");
    const scan = spec.scan === "y" ? 1 : 0;
    const header = element("tr");
    header.append(element("th", "", scan ? spec.yLabel : spec.xLabel));
    const lines = spec.series.filter(item => !item.marks);
    for (const item of lines) header.append(element("th", "", `${item.name}${spec.valueUnit ? ` (${spec.valueUnit.trim()})` : ""}`));
    const head = element("thead");
    head.append(header);
    const body = element("tbody");
    const points = spec.series[0].points;
    const stride = Math.max(1, Math.ceil(points.length / 240));
    for (let i = 0; i < points.length; i += stride) {
      const row = element("tr");
      const label = element("th", "", format(points[i][scan], scan ? digits.y : digits.x));
      label.scope = "row";
      row.append(label);
      for (const item of lines) {
        const value = item.points[Math.min(i, item.points.length - 1)][1 - scan];
        row.append(element("td", "", spec.yFormat ? valueY(value) : format(value, (scan ? digits.x : digits.y) + 1)));
      }
      body.append(row);
    }
    grid.append(head, body);
    scroll.append(grid);
    details.append(scroll);
    if (stride > 1) details.append(element("p", "path", spec.tableNote || `Every ${stride}th sample is listed. The CSV download holds every time step.`));
    return details;
  }

  window.WindformaCharts = { chart, format };
})();
