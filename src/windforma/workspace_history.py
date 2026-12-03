"""Prepare compact residual histories for the case workbench."""

import csv
from html import escape
from math import isfinite
from pathlib import Path
from .workspace_static import static_url


HISTORY_FILE = "convergence.csv"
HISTORY_LIMIT = 16 * 1024 * 1024


def residual_history_preview(path: Path) -> dict:
    if path.stat().st_size > HISTORY_LIMIT:
        raise ValueError("The convergence history exceeds the 16 MiB preview limit. Use the original CSV.")
    samples = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        dissipation = "omega" if "omega_initial_residual" in (reader.fieldnames or ()) else "epsilon"
        residual_groups = (("Ux", "Uy", "Uz"), ("p",), ("k", dissipation))
        needed = {"iteration", *(f"{name}_initial_residual" for group in residual_groups for name in group)}
        if not needed.issubset(reader.fieldnames or ()):
            raise ValueError("The convergence history is missing iterations or residuals.")
        for row in reader:
            try:
                index = int(row["iteration"])
                groups = [tuple(float(row[f"{name}_initial_residual"]) for name in group) for group in residual_groups]
            except (TypeError, ValueError) as error:
                raise ValueError(f"Unable to read convergence history row {reader.line_num}.") from error
            if (index <= (samples[-1][0] if samples else 0)
                    or not all(isfinite(value) and value >= 0 for group in groups for value in group)):
                raise ValueError(f"Invalid iteration number or residual in convergence history row {reader.line_num}.")
            samples.append((index, *(max(group) for group in groups)))
    if not samples:
        raise ValueError("The convergence history contains no iterations to display.")
    first, last = samples[0], samples[-1]
    total = len(samples)
    if total > 752:
        retained = {first, last}
        for index in range(250):
            bucket = samples[index * total // 250:(index + 1) * total // 250]
            for column in range(1, 4):
                retained.add(max(bucket, key=lambda row: row[column]))
        samples = sorted(retained)
    return {"samples": samples, "total_iterations": total, "last": last}


def render_residual_history(url: str, turbulence_model: str | None = None) -> str:
    dissipation = "ω" if turbulence_model == "kOmegaSST" else "ε"
    return f'''
    <section class="history panel" aria-labelledby="history-heading" data-history-url="{escape(url)}">
      <div class="shape-bar"><h2 id="history-heading">Residuals by iteration</h2>
        <div class="history-legend" role="group" aria-label="Residual series">
          <label><input type="checkbox" data-series="0" checked>Velocity U</label>
          <label><input type="checkbox" data-series="1" checked>Pressure p</label>
          <label><input type="checkbox" data-series="2" checked>Turbulence k·{dissipation}</label>
        </div>
      </div>
      <canvas role="img" aria-label="OpenFOAM initial residuals by iteration on a log scale" width="640" height="260">OpenFOAM convergence history</canvas>
      <p class="shape-caption" data-history-status role="status">Loading convergence history</p>
    </section>
    <script src="{static_url("history.js")}" defer></script>'''
