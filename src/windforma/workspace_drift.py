"""Present the same drift check in the workspace and in a standalone report."""

from html import escape


STATUS = {"within": "Within limit", "at_limit": "At limit", "exceeds": "Exceeds limit"}


def utilization(value):
    used, status = value["utilization_pct"], value["status"]
    display = f"{used:,.2f}" if used < 1e6 else f"{used:.4g}"
    if display == "100.00" and status != "at_limit":
        return ("<" if status == "within" else ">") + "100%"
    return display + "%"


def drift_panel(check, *, form="", history_url=None):
    parts = ['<section class="drift-panel appendix" id="drift-check"><h2>Project drift check</h2>']
    if form:
        parts.append(form)
    if not check:
        return "".join(parts) + "</section>"
    parts.append(f'<p>Project limit <strong>{check["limit_pct"]}%</strong> · Each global axis is checked separately for this load case.</p>')
    if check["status"] == "not_evaluated":
        return "".join(parts) + "<p>Resolve the comparison review before evaluating drift.</p></section>"
    intervals = check["intervals"]
    parts.append('<div class="drift-cards">')
    for role, model in check["models"].items():
        row = intervals[model["governing_index"]]
        v = row[role]
        title = f'{escape(row["attachment"])} · Global {row["axis"].upper()}'
        link = f'<a href="{escape(history_url(row))}">View {role} governing history</a>' if history_url else ""
        tie = f' · {model["tied_count"]} tied maxima' if model["tied_count"] > 1 else ""
        parts.append(f'''<article class="drift-card drift-{v["status"]}"><h3>{role.title()}</h3>
        <p class="drift-status">{STATUS[v["status"]]}</p>
        <p class="drift-number">{escape(utilization(v))} <small>of limit</small></p>
        <p><strong>{title}</strong>{tie}<br>{row["lower_z_m"]:g}–{row["upper_z_m"]:g} m · {v["signed_peak_pct"]:+.5g}% at {v["time_s"]:.5g} s</p>
        <p>Above limit in {model["exceeded_count"]} of {len(intervals)} component checks.</p>{link}</article>''')
    parts.append('</div><p>Utilization = |peak drift (%)| ÷ project limit (%) × 100. '
                 'Exactly 100% meets the entered limit. Each peak uses the relative displacement between adjacent attachments.</p>'
                 '<div class="table-wrap table-scroll" tabindex="0" role="region" aria-label="Drift utilization by attachment and axis">'
                 '<table><caption>Drift utilization by attachment and axis</caption><thead><tr><th scope="col">Attachment · axis</th>'
                 '<th scope="col">Baseline use</th>'
                 '<th scope="col">Candidate use</th></tr></thead><tbody>')
    for row in intervals:
        parts.append(f'<tr><th scope="row">{escape(row["attachment"])} · {row["axis"].upper()}'
                     f'<small>{row["lower_z_m"]:g}–{row["upper_z_m"]:g} m</small></th>')
        for role in ("baseline", "candidate"):
            v = row[role]
            parts.append(f'<td>{escape(utilization(v))}<small class="drift-cell-{v["status"]}">{STATUS[v["status"]]}</small></td>')
        parts.append("</tr>")
    return "".join(parts) + "</tbody></table></div></section>"
