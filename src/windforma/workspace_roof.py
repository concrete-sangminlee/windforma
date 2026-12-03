from html import escape


ZONE_NAMES = ("Field", "Edge", "Corner")


def roof_plan(record: dict) -> str:
    length, width, edge = (record[key] for key in ("length_x_m", "length_y_m", "edge_width_m"))
    scale = min(470 / length, 235 / width)
    w, h, a = length * scale, width * scale, edge * scale
    left, top = (500 - w) / 2, (265 - h) / 2

    def rect(x, y, dx, dy, css, title=""):
        return (f'<rect class="{css}" x="{left + x:.8g}" y="{top + h - y - dy:.8g}" '
                f'width="{dx:.8g}" height="{dy:.8g}"><title>{escape(title)}</title></rect>')

    regions = [rect(0, 0, w, h, "roof-edge", "Edge strip"), rect(a, a, w-2*a, h-2*a, "roof-field", "Field")]
    for x in (0, w-a):
        for y in (0, h-a):
            regions.append(rect(x, y, a, a, "roof-corner", "Corner"))
    for row in record["panels"]:
        x, y = row["x_min_m"], row["y_min_m"]
        regions.append(rect(x*scale, y*scale, (row["x_max_m"]-x)*scale, (row["y_max_m"]-y)*scale,
                            "roof-panel", f'{row["id"]} · {ZONE_NAMES[row["zone"]-1]}'))
    return f'''<figure class="panel roof-plan"><svg viewBox="0 0 500 265" role="img" aria-label="Roof plan with edge strips, corners and panel footprints">
      {"".join(regions)}</svg><figcaption>Roof {length:g} × {width:g} m · edge strip {edge:g} m ·
      red outlines mark panel footprints. X increases to the right and Y upwards.</figcaption></figure>'''


def render_roof_report(record: dict) -> str:
    rows, trace = [], []
    for row in record["panels"]:
        name = escape(row["id"])
        zone = f'{row["zone"]} · {ZONE_NAMES[row["zone"] - 1]}'
        basis = "Code minimum" if row["governing"] == "minimum_pressure" else "Net pressure"
        rows.append(f'<tr><th scope="row">{name}</th><td>{zone}</td><td>{row["effective_area_m2"]:g}</td>'
                    f'<td>{row["design_uplift_pa"]/1000:+.3f}</td><td>{row["signed_force_n"]/1000:+.3f}</td><td>{basis}</td></tr>')
        trace.append(f'<tr><th scope="row">{name}</th><td>{row["external_negative"]:+.4g}</td>'
                     f'<td>{row["positive_internal_net_pa"]/1000:+.3f}</td><td>{row["negative_internal_net_pa"]/1000:+.3f}</td>'
                     f'<td>{escape(row["external_coefficient_source"])}</td></tr>')
    controlling = min(record["panels"], key=lambda panel: panel["design_uplift_pa"])
    return f'''
      <section class="diagnostics" aria-labelledby="roof-results"><h2 id="roof-results">Flat-roof uplift</h2>
        <p class="path">Exterior suction on a flat enclosed building. Negative pressure acts outward, lifting the roof.</p>
        <div class="roof-overview">{roof_plan(record)}
          <dl class="metrics roof-metrics">
            <div><dt>Peak design uplift · {escape(controlling["id"])}</dt><dd>{controlling["design_uplift_pa"]/1000:+.3f}<small>kPa</small></dd></div>
            <div><dt>Cladding roof velocity pressure</dt><dd>{record["roof_velocity_pressure_pa"]/1000:.3f}<small>kPa</small></dd></div>
          </dl></div>
        <div class="panel table-scroll" role="region" aria-label="Roof panel uplift results" tabindex="0"><table>
          <thead><tr><th>Panel</th><th>Zone</th><th>Effective area (m²)</th><th>Uplift (kPa)</th><th>Signed force (kN)</th>
          <th>Governing basis</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
        <details class="panel case-inputs cladding-trace"><summary>Inspect roof pressure coefficients</summary>
          <p class="path">{record["equation"]} · {record["external_reference"]} · terrain {record["factors"]["terrain"]} ·
          Kᴅ {record["factors"]["directionality_speed_factor"]:g} · minimum uplift magnitude 0.675 kPa under §5.4(2).
          Internal coefficients {record["internal_positive"]:+g} and {record["internal_negative"]:+g} · {escape(record["internal_source"])}.</p>
          <div class="table-scroll" role="region" aria-label="Roof pressure trace" tabindex="0"><table>
          <thead><tr><th>Panel</th><th>Exterior suction</th><th>Int+ net (kPa)</th><th>Int− net (kPa)</th>
          <th>Exterior coefficient source</th></tr></thead><tbody>{"".join(trace)}</tbody></table></div>
        </details>
        <button class="secondary" type="submit" form="design-input" name="format" value="roof-csv">Roof uplift CSV</button>
      </section>'''
