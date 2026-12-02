"""Prepare compact residual histories for the case workbench."""

import csv
from html import escape
from math import isfinite
from pathlib import Path


HISTORY_FILE = "convergence.csv"
HISTORY_LIMIT = 16 * 1024 * 1024
RESIDUAL_GROUPS = (("Ux", "Uy", "Uz"), ("p",), ("k", "epsilon"))


def residual_history_preview(path: Path) -> dict:
    if path.stat().st_size > HISTORY_LIMIT:
        raise ValueError("수렴 이력이 16 MiB보다 큽니다. 원본 CSV를 사용하세요.")
    samples = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        needed = {"iteration", *(f"{name}_initial_residual" for group in RESIDUAL_GROUPS for name in group)}
        if not needed.issubset(reader.fieldnames or ()):
            raise ValueError("수렴 이력에서 반복 번호와 잔차를 찾을 수 없습니다.")
        for row in reader:
            try:
                index = int(row["iteration"])
                groups = [tuple(float(row[f"{name}_initial_residual"]) for name in group) for group in RESIDUAL_GROUPS]
            except (TypeError, ValueError) as error:
                raise ValueError(f"수렴 이력 {reader.line_num}행의 값을 읽을 수 없습니다.") from error
            if (index <= (samples[-1][0] if samples else 0)
                    or not all(isfinite(value) and value >= 0 for group in groups for value in group)):
                raise ValueError(f"수렴 이력 {reader.line_num}행의 반복 번호 또는 잔차가 올바르지 않습니다.")
            samples.append((index, *(max(group) for group in groups)))
    if not samples:
        raise ValueError("표시할 반복 이력이 없습니다.")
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


def render_residual_history(url: str) -> str:
    return f'''
    <section class="history panel" aria-labelledby="history-heading" data-history-url="{escape(url)}">
      <div class="shape-bar"><h2 id="history-heading">반복별 잔차</h2>
        <div class="history-legend" role="group" aria-label="잔차 항목">
          <label><input type="checkbox" data-series="0" checked>속도 U</label>
          <label><input type="checkbox" data-series="1" checked>압력 p</label>
          <label><input type="checkbox" data-series="2" checked>난류 k·ε</label>
        </div>
      </div>
      <canvas role="img" aria-label="OpenFOAM 반복별 초기 잔차, 로그 스케일" width="640" height="260">OpenFOAM 수렴 이력</canvas>
      <p class="shape-caption" data-history-status role="status">수렴 이력 읽는 중</p>
    </section>
    <script src="/history.js" defer></script>'''
