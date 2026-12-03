"""Run an isolated OpenSees import and display its evidence in the workspace."""

from html import escape
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


TITLE = "Structural import verification"


def run_structural_import(case: Path, loads: bytes, schedule: bytes) -> dict:
    with TemporaryDirectory(prefix="windforma-import-") as directory:
        inputs = Path(directory)
        loads_path = inputs / "loads.csv"
        schedule_path = inputs / "schedule.csv"
        loads_path.write_bytes(loads)
        schedule_path.write_bytes(schedule)
        process = subprocess.run([sys.executable, "-m", "windforma", "verify-story-import", str(case),
                                  str(loads_path), str(schedule_path)], capture_output=True, text=True)
    if process.returncode not in (0, 2) or not process.stdout.strip():
        detail = next((line.removeprefix("windforma: ") for line in process.stderr.splitlines()
                       if line.startswith("windforma: ")), "OpenSees could not complete the import.")
        raise ValueError(detail)
    return json.loads(process.stdout)


def render_structural_import(report: dict, download_url: str, back: str) -> str:
    stories = report["stories"]
    passed = sum(row["matches"] for row in stories)
    verified = report["verified"]
    status = "Import verified" if verified else "Review import discrepancies"
    rows = []
    for row in stories:
        expected = row["pressure_at_node"]
        errors = [max(abs(a-b), abs(c-b)) for a, b, c in zip(row["imported_at_node"], expected,
                                                             row["element_end_actions"], strict=True)]
        scaled = [value / 1000 for value in row["element_end_actions"]]
        loads = "".join("<td>" + (f"{value:.2e}" if 0 < abs(value) < 0.0005 else f"{value:,.3f}") + "</td>"
                        for value in scaled)
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{loads}<td>{max(errors[:3]):.2e}</td>'
                    f'<td>{max(errors[3:]):.2e}</td><td>{"Pass" if row["matches"] else "Review"}</td></tr>')
    reactions = []
    for axis, integrated, native, reaction in zip(("Fx", "Fy", "Fz", "Mx", "My", "Mz"), report["pressure_at_origin"],
            report["openfoam_pressure_at_origin"], report["reaction_at_origin"], strict=True):
        unit = "kN" if axis.startswith("F") else "kN·m"
        reactions.append(f'<tr><th scope="row">{axis} ({unit})</th><td>{integrated/1000:,.3f}</td>'
                         f'<td>{native/1000:,.3f}</td><td>{reaction/1000:,.3f}</td></tr>')
    headings = ("Story", "Fx (kN)", "Fy (kN)", "Fz (kN)", "Mx (kN·m)", "My (kN·m)", "Mz (kN·m)",
                "Max ΔF (N)", "Max ΔM (N·m)", "Check")
    base = ", ".join(f"{value:g}" for value in report["frame"]["base_xyz_m"])
    errors = report["native_coefficient_errors"]
    checks = report["checks"]
    check_labels = (("pressure_integration", "Face integration"), ("support_equilibrium", "Support equilibrium"),
                    ("openfoam_pressure_resultant", "OpenFOAM resultant"))
    summary = " · ".join(f'{label} ({"pass" if checks[key] else "review"})' for key, label in check_labels)
    link = f'<a class="secondary" href="{escape(download_url)}">Download OpenSees record JSON</a>' if download_url else ""
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← Case results</a></nav>
    <div class="intro detail-intro"><div><h1>{TITLE}</h1>
    <p class="path">{escape(report["load_case"])} · Wind from {report["wind_from_deg"]:g}° · OpenSees {escape(report["opensees_version"])}</p>
    </div><span class="status {"passed" if verified else "review"}">{status}</span></div>
    <dl class="metrics"><div><dt>Base shear</dt><dd>{report["base_shear_n"]/1000:,.3f}<small>kN</small></dd></div>
    <div><dt>Overturning at origin</dt><dd>{report["overturning_moment_nm"]/1e6:,.6f}<small>MN·m</small></dd></div>
    <div><dt>Verified stories</dt><dd>{passed} / {len(stories)}</dd></div></dl>
    <section class="diagnostics" aria-labelledby="joint-check"><h2 id="joint-check">Story forces and couples</h2>
    <p>OpenSees element-end actions at each attachment node. Each error is the largest difference between the
    integrated pressure and either the imported CSV or the recovered action.</p>
    <div class="panel table-scroll" tabindex="0" role="region" aria-label="Signed story actions"><table><thead><tr>
    {"".join(f'<th scope="col">{label}</th>' for label in headings)}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>
    <section class="diagnostics" aria-labelledby="reaction-check"><h2 id="reaction-check">Support equilibrium</h2>
    <p>All moments use the model origin. The fixed support at ({base}) m reacts against the applied pressure.</p>
    <div class="panel table-scroll" tabindex="0" role="region" aria-label="Forces and moments at the origin"><table>
    <thead><tr><th scope="col">Component</th><th scope="col">Integrated pressure</th><th scope="col">OpenFOAM pressure</th>
    <th scope="col">Support reaction</th></tr></thead><tbody>{"".join(reactions)}</tbody></table></div>
    <p>{summary}</p><p class="path">Normalized OpenFOAM residuals · Force {errors["force"]:.2e} ·
    Moment {errors["moment"]:.2e} · Limit {errors["limit"]:.0e}</p>{link}</section>'''
