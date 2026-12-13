"""Check STL geometry submitted by the local workspace form."""

from email import policy
from email.parser import BytesParser
from html import escape
from math import isfinite
from secrets import compare_digest

from .stl import decode_stl, vertex_bounds
from .stl_topology import shell_topology


STL_LIMIT = 12 * 1024 * 1024
UNIT_SCALES = {"m": 1.0, "cm": 0.01, "mm": 0.001, "ft": 0.3048}
TOPOLOGY_FIELDS = (
    ("open_edges", "Open edges"), ("nonmanifold_edges", "Edges shared by three or more faces"),
    ("same_direction_shared_edges", "Shared edges with inconsistent orientation"),
    ("pinched_vertices", "Face groups that meet at a single vertex"),
    ("duplicate_faces", "Duplicate triangles"), ("degenerate_faces", "Zero-area triangles"),
)


def multipart_upload(content_type: str, body: bytes, token: str, fields: tuple[str, ...],
                     repeated: tuple[str, ...] = ()) -> tuple[dict, dict]:
    if "\r" in content_type or "\n" in content_type:
        raise ValueError("Use the upload form for this operation.")
    header = f"Content-Type: {content_type}\r\n\r\n".encode("ascii")
    message = BytesParser(policy=policy.default).parsebytes(header + body)
    if message.defects or not message.is_multipart():
        raise ValueError("Unable to read the upload.")
    values = {}
    filenames = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if (name not in ("token", *fields) or (name in values and name not in repeated) or part.is_multipart() or part.defects
                or part.get_content_disposition() != "form-data" or part.get("Content-Transfer-Encoding") is not None):
            raise ValueError("Use the upload form for this operation.")
        data = part.get_payload(decode=True)
        if not isinstance(data, bytes):
            raise ValueError("Unable to read the upload.")
        if name in repeated:
            values.setdefault(name, []).append(data)
            filenames.setdefault(name, []).append(part.get_filename())
        else:
            values[name] = data
            filenames[name] = part.get_filename()
    if not compare_digest(values.get("token", b""), token.encode("ascii")):
        raise PermissionError("Invalid workspace form token")
    return values, filenames


def geometry_upload(content_type: str, body: bytes, token: str,
                    fields: dict[str, int], *, context: bool = False) -> tuple:
    controls = ("unit", "geometry", *fields, "surroundings") if context else ("unit", "geometry", *fields)
    values, filenames = multipart_upload(content_type, body, token, controls)
    unit = values.get("unit", b"").decode("ascii")
    data = values.get("geometry", b"")
    filename = filenames.get("geometry") or ""
    if unit not in UNIT_SCALES or not filename.lower().endswith(".stl") or not data or len(data) > STL_LIMIT:
        raise ValueError("Choose one STL file up to 12 MiB and specify its model units.")
    form = {name: values.get(name, b"").decode("utf-8") for name in fields}
    if any(len(value) > fields[name] for name, value in form.items()):
        raise ValueError("Check the length of the input fields.")
    surrounds = None
    context_name = filenames.get("surroundings") or ""
    context_data = values.get("surroundings", b"")
    if context_name or context_data:
        if not context_name.lower().endswith(".stl") or not 0 < len(context_data) <= STL_LIMIT:
            raise ValueError("Choose a surroundings STL up to 12 MiB.")
        surrounds = context_name, context_data
    return filename, unit, data, form, surrounds


def geometry_fields(unit: str, *, context: bool = False) -> str:
    options = "".join(f'<option value="{item}"{" selected" if item == unit else ""}>{item}</option>'
                      for item in UNIT_SCALES)
    surroundings = '''
      <label class="context-upload">Surroundings STL (optional)<input type="file" name="surroundings" accept=".stl"
        aria-describedby="context-frame"></label>
      <p id="context-frame" class="path">Use the same source units and coordinate frame as the target STL.</p>''' if context else ""
    return f'''
      <div class="setup-fields">
        <label>STL file<input type="file" name="geometry" accept=".stl" required aria-describedby="stl-size"></label>
        <label>Model units<select name="unit">{options}</select></label>
      </div>
      <p id="stl-size" class="path">ASCII or binary STL up to 12 MiB per file</p>
      {surroundings}'''


def render_geometry_form(token: str, unit: str = "m", result: str = "", error: str = "") -> str:
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="/">← Cases</a></nav>
    <div class="intro detail-intro"><div><h1>Check STL geometry</h1>
      <p class="path">Review edges and triangle connectivity before generating a mesh.</p></div></div>
    <form action="/geometry" method="post" enctype="multipart/form-data" class="setup panel">
      <input type="hidden" name="token" value="{escape(token)}">
      {error_note}
      {geometry_fields(unit)}
      <button class="primary geometry-submit" type="submit">Check geometry</button>
    </form>
    {result}'''


def inspect_geometry(filename: str, unit: str, data: bytes) -> str:
    scale = UNIT_SCALES[unit]
    encoding, triangles = decode_stl(data)
    report = shell_topology(triangles, scale)
    passed = report["outward_nonzero_shells"]
    state, text = ("passed", "Geometry checks passed") if passed else ("review", "Review geometry")
    rows = "".join(f'<tr><th scope="row">{label}</th><td>{report[key]:,}</td></tr>'
                   for key, label in TOPOLOGY_FIELDS)
    volumes = [component["signed_volume_m3"] for component in report["components"]]
    result_text = (f'Closed shells {len(volumes):,} · total volume {sum(volumes):,.6g} m³' if passed else
                   'Review the findings, correct the model, and export it with outward-facing normals.')
    lower, upper = (tuple(value * scale for value in point) for point in vertex_bounds(triangles))
    extents = []
    for axis, start, end in zip("XYZ", lower, upper, strict=True):
        span = end - start
        if not all(map(isfinite, (start, end, span))):
            raise ValueError("Geometry coordinates are out of range. Check the model units.")
        extents.append(f'<tr><th scope="row">{axis}</th><td>{start:,.6g}</td>'
                       f'<td>{end:,.6g}</td><td>{span:,.6g}</td></tr>')
    return f'''
      <section class="diagnostics" aria-labelledby="geometry-result">
        <h2 id="geometry-result">{escape(filename)}</h2>
        <p><span class="status {state}">{text}</span></p>
        <p>{result_text}</p>
        <p class="path">{encoding.upper()} · {len(triangles):,} triangles · source units {unit}</p>
        <div class="panel geometry-bounds"><table>
          <caption>Source coordinate bounds (m)</caption>
          <thead><tr><th scope="col">Axis</th><th scope="col">Minimum</th><th scope="col">Maximum</th>
            <th scope="col">Length</th></tr></thead>
          <tbody>{"".join(extents)}</tbody>
        </table></div>
        <div class="panel"><table><thead><tr><th scope="col">Check</th><th scope="col">Count</th></tr></thead>
          <tbody>{rows}</tbody></table></div>
        <p class="path">The OpenFOAM pre-mesh check detects intersecting surfaces.</p>
      </section>'''
