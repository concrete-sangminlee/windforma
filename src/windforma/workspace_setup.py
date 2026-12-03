"""Read the browser's rectangular building setup as an existing Windforma Job."""

from hashlib import sha256
from html import escape
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unicodedata import category, normalize

from .abl_observations import read_inlet_observations
from .case import prepare_case
from .config import Job, RANS_MODELS, STL_TURBULENCE_ADVECTION
from .stl import decode_stl, vertex_bounds
from .stl_context import CONTEXT_SURFACE
from .stl_copy import copy_stl_mesh
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh
from .stl_mesh_report import stl_mesh_report
from .stl_transform import normalize_stl, normalize_stl_context
from .workspace_geometry import UNIT_SCALES, geometry_fields
from .workspace_static import static_url
from .workspace_runs import (
    STL_MESH_REPORT, STL_PREPARATION, record_workspace_box, record_workspace_stl, verify_workspace_stl_mesh,
    verify_workspace_stl_solve, workspace_stl_inputs,
)


BUILDING_FIELDS = (
    ("width_m", "East–west width (m)", "20"),
    ("depth_m", "North–south depth (m)", "15"),
    ("height_m", "Building height (m)", "40"),
)
WIND_FIELDS = (
    ("from_deg", "Wind from (°)", "270"),
    ("reference_speed_m_s", "Reference mean speed (m/s)", "20"),
    ("reference_height_m", "Reference height (m)", "40"),
    ("roughness_length_m", "Inlet roughness length (m)", "0.1"),
)
AIR_FIELDS = (
    ("ground_roughness_length_m", "Ground roughness length (m)", ""),
    ("air_density_kg_m3", "Air density (kg/m³)", "1.225"),
)
SOLVER_FIELDS = (
    ("cells_per_height", "Cells per building height", "8"),
    ("iterations", "Maximum iterations", "400"),
    ("ranks", "MPI ranks", "1"),
)
DOMAIN_FIELDS = (
    ("upstream_h", "Upstream clearance (H)", "5"),
    ("downstream_h", "Downstream clearance (H)", "15"),
    ("lateral_h", "Lateral clearance (H)", "5"),
    ("above_roof_h", "Clearance above roof (H)", "5"),
)
SURFACE_FIELDS = (
    ("refinement_level", "Target surface refinement level", "2"),
    ("context_refinement_level", "Surroundings surface refinement level", ""),
)
WAKE_LENGTH = (("wake_length_h", "Wake length (H)", ""),)
WAKE_LEVEL = (("wake_level", "Wake refinement level", ""),)
WALL_DISTANCE = (("wall_refine_distance_m", "Target wall refinement distance (m)", ""),)
WALL_LEVEL = (("wall_refine_level", "Near-wall refinement level", ""),)
LAYER_COUNT = (("wall_layers", "Number of wall layers", ""),)
LAYER_FIELDS = (
    ("first_layer_m", "First-layer thickness (m)", ""),
    ("layer_expansion", "Layer expansion ratio", ""),
)
STL_GRID_FIELDS = SURFACE_FIELDS + WAKE_LENGTH + WAKE_LEVEL + WALL_DISTANCE + WALL_LEVEL + LAYER_COUNT + LAYER_FIELDS
INLET_CSV_LIMIT = 2400
STL_SETUP_FIELDS = {
    "name": 128,
    **{key: 128 for key, _, _ in WIND_FIELDS + AIR_FIELDS + SOLVER_FIELDS + DOMAIN_FIELDS + STL_GRID_FIELDS},
    "inlet_csv": INLET_CSV_LIMIT, "turbulence_model": 32, "turbulence_advection": 32,
}


def setup_name(values: dict[str, str]) -> str:
    name = normalize("NFC", values.get("name", "").strip())
    if (not 1 <= len(name) <= 64 or not name[0].isalnum()
            or any(not (part.isalnum() or part in "-_" or category(part).startswith("M")) for part in name)):
        raise ValueError("Case names must contain 1–64 characters and start with a letter or number. Hyphens, underscores and combining marks are allowed.")
    if len(name.encode("utf-8")) > 255:
        raise ValueError("Case name is too long for a folder name in UTF-8. Enter a shorter name.")
    return name


def integer_settings(values: dict[str, str], fields: tuple, minimum: int) -> dict[str, int]:
    settings = {}
    for key, label, _ in fields:
        value = values.get(key, "").strip()
        if value:
            try:
                settings[key] = int(value)
                if settings[key] < minimum:
                    raise ValueError(value)
            except ValueError as error:
                raise ValueError(f"Enter a whole number of at least {minimum} for {label}.") from error
    return settings


def float_settings(values: dict[str, str], fields: tuple) -> dict[str, float]:
    settings = {}
    for key, label, _ in fields:
        value = values.get(key, "").strip()
        if value:
            try:
                settings[key] = float(value)
            except ValueError as error:
                raise ValueError(f"Enter a number for {label}.") from error
    return settings


def setup_job(values: dict[str, str], dimensions: tuple[float, ...] | None = None) -> tuple[str, Job]:
    name = setup_name(values)
    inputs = {}
    for section, fields in (("building", BUILDING_FIELDS), ("wind", WIND_FIELDS)):
        if section == "building" and dimensions is not None:
            inputs[section] = dict(zip((key for key, _, _ in fields), dimensions, strict=True))
            continue
        section_values = {}
        for key, label, _ in fields:
            try:
                section_values[key] = float(values.get(key, ""))
            except ValueError as error:
                raise ValueError(f"Enter a number for {label}.") from error
        inputs[section] = section_values
    inputs["wind"].update(float_settings(values, AIR_FIELDS))
    inputs["domain"] = float_settings(values, DOMAIN_FIELDS)
    solver = integer_settings(values, SOLVER_FIELDS, 1)
    if dimensions is not None:
        solver.update({key: values[key] for key in ("turbulence_model", "turbulence_advection") if values.get(key)})
    if solver:
        inputs["solver"] = solver
    inlet_csv = values.get("inlet_csv", "").strip()
    if inlet_csv:
        if len(inlet_csv) > INLET_CSV_LIMIT:
            raise ValueError(f"The measured inlet profile CSV can contain up to {INLET_CSV_LIMIT:,} characters.")
        try:
            rows = read_inlet_observations(inlet_csv.encode("utf-8"))
        except ValueError as error:
            raise ValueError(f"Check the measured inlet profile CSV columns and values. {error}") from error
        inputs["wind"]["inlet_velocity_profile"] = [(height, speed) for height, speed, _ in rows]
        if rows[0][2] is not None:
            inputs["wind"]["inlet_tke_profile"] = [(height, k) for height, _, k in rows]
    try:
        return name, Job.from_mapping(inputs)
    except ValueError as error:
        raise ValueError(f"Check the case inputs. {error}") from error


def publish_prepared_directory(case: Path, destination: Path, manifest: str) -> None:
    destination.mkdir()
    for item in case.iterdir():
        if item.name != manifest:
            item.replace(destination / item.name)
    (case / manifest).replace(destination / manifest)


def duplicate_checked_stl(source: Path, prepared: Path) -> None:
    assets = ("geometry-source.stl", "geometry-import.json")
    if (source / CONTEXT_SURFACE).is_file():
        assets += ("context-source.stl", "target-transform.json")
    if any((source / file).is_symlink() or not (source / file).is_file() for file in assets):
        raise ValueError("Check the original STL and its coordinate transform.")
    data = {file: (source / file).read_bytes() for file in assets}
    snapshot = json.loads((source / STL_PREPARATION).read_bytes())
    expected = snapshot.get("sha256") if isinstance(snapshot, dict) and snapshot.get("schema_version") == 1 else None
    if not isinstance(expected, dict):
        raise ValueError("Check the original STL fingerprint record.")
    if any(sha256(raw).hexdigest() != expected.get(file) for file, raw in data.items()):
        raise ValueError("The original geometry file or coordinate transform has changed.")
    copy_stl_mesh(source, prepared)
    if sha256((prepared / "system/fvSchemes").read_bytes()).hexdigest() != expected.get("system/fvSchemes"):
        raise ValueError("The source mesh solver settings have changed.")
    for file, raw in data.items():
        (prepared / file).write_bytes(raw)
    record_workspace_stl(prepared)
    verify_workspace_stl_solve(prepared)
    report = stl_mesh_report(prepared)
    (prepared / STL_MESH_REPORT).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def duplicate_stl_inputs(source: Path, prepared: Path) -> None:
    for filename in (*workspace_stl_inputs(source), STL_PREPARATION):
        relative = Path(filename)
        path = source / relative
        if not path.is_file() or any((source / part).is_symlink() for part in (relative, *relative.parents)):
            raise ValueError(f"Unable to recover the original STL input {filename}.")
        target = prepared / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(path, target)
    verify_workspace_stl_mesh(prepared)


def duplicate_workspace_case(root: Path, source: Path, values: dict[str, str], *, imported: bool) -> str:
    name = setup_name(values)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(prefix=".windforma-copy-", dir=root) as folder:
        prepared = Path(folder) / "case"
        if imported and (source / "stl-checked-mesh.json").is_file():
            duplicate_checked_stl(source, prepared)
        elif imported:
            duplicate_stl_inputs(source, prepared)
        else:
            prepare_case(Job.read_case(source), prepared)
            record_workspace_box(prepared)
        publish_prepared_directory(prepared, destination, "inputs.json")
    return name


def duplicate_case_form(source: str, back: str, token: str, study: str | None,
                        name: str = "", error: str = "", *, imported: bool, checked: bool = False) -> str:
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    scope = f'<input type="hidden" name="study" value="{escape(study)}">' if study else ""
    if checked:
        description = "Prepare a new case using the original inputs and checked STL mesh."
    elif imported:
        description = "Copy the verified geometry, wind and mesh settings into a new case to build a fresh mesh."
    else:
        description = "Prepare a new OpenFOAM case using the original inputs."
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← Source case</a></nav>
    <div class="intro detail-intro"><div><h1>Duplicate case</h1><p class="path">{escape(source)}</p></div></div>
    <form action="/duplicate" method="post" class="panel setup">
      <input type="hidden" name="token" value="{escape(token)}">
      <input type="hidden" name="source" value="{escape(source)}">{scope}
      {alert}
      <label class="case-name">New case name<input name="name" maxlength="128" required value="{escape(name)}"></label>
      <p class="path">{description}</p>
      <button class="primary" type="submit">Create new case</button>
    </form>'''


def prepare_workspace_stl(root: Path, filename: str, unit: str, data: bytes, values: dict[str, str],
                          surroundings: tuple[str, bytes] | None = None) -> str:
    name = setup_name(values)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    surfaces = integer_settings(values, SURFACE_FIELDS, 0)
    target_level = surfaces.get("refinement_level", 2)
    context_level = surfaces.get("context_refinement_level")
    if context_level is not None and surroundings is None:
        raise ValueError("Choose a surroundings STL to set its surface refinement level.")
    wake_length = float_settings(values, WAKE_LENGTH).get("wake_length_h")
    wake_level = integer_settings(values, WAKE_LEVEL, 0).get("wake_level")
    if wake_length is None and wake_level is not None:
        raise ValueError("Enter a wake length to set the wake refinement level.")
    wall_distance = float_settings(values, WALL_DISTANCE).get("wall_refine_distance_m")
    wall_level = integer_settings(values, WALL_LEVEL, 0).get("wall_refine_level")
    if wall_distance is None and wall_level is not None:
        raise ValueError("Enter a target wall refinement distance to set the near-wall level.")
    near_wall = (NearWallRefinement(wall_distance, target_level if wall_level is None else wall_level)
                 if wall_distance is not None else None)
    layer_count = integer_settings(values, LAYER_COUNT, 1).get("wall_layers")
    layer_settings = float_settings(values, LAYER_FIELDS)
    if layer_count is None and layer_settings:
        raise ValueError("Enter the number of wall layers to specify thickness or expansion.")
    if layer_count is not None and "first_layer_m" not in layer_settings:
        raise ValueError("Enter the first-layer thickness to generate wall layers.")
    layers = (WallLayers(layer_count, layer_settings["first_layer_m"], layer_settings.get("layer_expansion", 1.25))
              if layer_count is not None else None)
    with TemporaryDirectory(prefix=".windforma-import-", dir=root) as directory:
        staging = Path(directory)
        source, normalized = staging / "source.stl", staging / "normalized.stl"
        source.write_bytes(data)
        transform = normalize_stl(source, normalized, UNIT_SCALES[unit])
        transform["output"] = "constant/triSurface/building.stl"
        context = None
        context_record = None
        if surroundings is not None:
            name_context, raw_context = surroundings
            context_source = staging / "context-source.stl"
            context_source.write_bytes(raw_context)
            transform_file = staging / "target-transform.json"
            transform_file.write_text(json.dumps(transform, indent=2) + "\n", encoding="utf-8")
            context = staging / "context.stl"
            context_record = normalize_stl_context(context_source, transform_file, context)
            context_record.update(source_name=name_context, output="constant/triSurface/context.stl")
        _, triangles = decode_stl(normalized.read_bytes())
        lower, upper = vertex_bounds(triangles)
        _, job = setup_job(values, tuple(high - low for low, high in zip(lower, upper, strict=True)))
        case = staging / "case"
        mesh = prepare_stl_mesh(job, normalized, case, target_level, wake_length, wake_level,
                                layers=layers, near_wall=near_wall,
                                context=context, context_level=context_level)
        if mesh["canonical_sha256"] != transform["output_sha256"]:
            raise ValueError("The normalized STL fingerprint differs from the mesh input.")
        source.replace(case / "geometry-source.stl")
        metadata = {**transform, "source_name": filename, "source_unit": unit}
        if context_record is not None:
            context_source.replace(case / "context-source.stl")
            transform_file.replace(case / "target-transform.json")
            metadata["surroundings"] = context_record
        (case / "geometry-import.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        record_workspace_stl(case)
        publish_prepared_directory(case, destination, "inputs.json")
    return name


def setup_form(token: str, values: dict[str, str] | None = None, error: str = "", *, imported: bool = False,
               tower: bool = False) -> str:
    values = {} if values is None else values
    imported = imported or tower

    def fields(items, *, constraints: str = 'required step="any"'):
        return "".join(f'<label>{label}<input type="number" {constraints} name="{key}" '
                       f'value="{escape(values.get(key, initial))}"></label>' for key, label, initial in items)

    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    heading = "Create STL case" if imported else "Create rectangular case"
    action = '/new-stl' if imported else '/new'
    enctype = ' enctype="multipart/form-data"' if imported else ''
    setup_hint = ("Choose the source units to convert the model to metres and align the building centre and base." if imported
                  else "Edit the example values to prepare OpenFOAM inputs.")
    geometry = (f'<fieldset><legend>Building STL</legend>{geometry_fields(values.get("unit", "m"), context=True)}</fieldset>' if imported
                else f'<fieldset><legend>Building dimensions</legend><div class="setup-fields">{fields(BUILDING_FIELDS)}</div></fieldset>')
    if tower:
        heading, action, enctype = "Run the tower example", "/new-tower", ""
        setup_hint = "Save a case with the example inputs, then build its mesh and run OpenFOAM."
        isolated = ' selected' if values.get("scene") == "isolated" else ""
        geometry = f'''
        <fieldset><legend>Building geometry</legend>
          <div class="tower-scene"><figure><img src="{static_url('example-scene.webp')}" alt="Tower and its western neighbor">
            <figcaption>Solved reference at 45°</figcaption></figure>
            <div><label>Scene<select name="scene">
              <option value="surrounded">Tower with neighboring building</option>
              <option value="isolated"{isolated}>Isolated tower</option></select></label>
              <p class="path">40 m tower on a 20 × 15 m footprint. The optional neighbor is 45 m west of the tower.</p>
            </div></div>
        </fieldset>'''
    inlet_csv = values.get("inlet_csv", "")
    profile_open = " open" if inlet_csv else ""
    air_open = " open" if any(values.get(key, initial) not in ("", initial) for key, _, initial in AIR_FIELDS) else ""
    solver_fields = SOLVER_FIELDS + (STL_GRID_FIELDS if imported else ())
    selected_model = values.get("turbulence_model", "kEpsilon")
    solver_changed = any(values.get(key, initial) not in ("", "2" if tower and key == "ranks" else initial)
                         for key, _, initial in solver_fields)
    selected_transport = values.get("turbulence_advection", "limitedLinear")
    solver_open = " open" if solver_changed or selected_model != "kEpsilon" or selected_transport != "limitedLinear" else ""
    model_control = ""
    if imported:
        options = "".join(
            f'<option value="{model}"{" selected" if model == selected_model else ""}>{label}</option>'
            for model, label in zip(RANS_MODELS, ("k–ε", "k–ω SST"), strict=True)
        )
        transport = "".join(
            f'<option value="{value}"{" selected" if value == selected_transport else ""}>{label}</option>'
            for value, label in zip(STL_TURBULENCE_ADVECTION, ("Limited linear", "Upwind"), strict=True)
        )
        model_control = (
            f'<label>Turbulence model <select name="turbulence_model">{options}</select></label>'
            f'<label>Turbulence transport <select name="turbulence_advection">{transport}</select></label>'
        )
    domain_open = " open" if any(values.get(key, initial) not in ("", initial) for key, _, initial in DOMAIN_FIELDS) else ""
    surfaces = f'''
      <div class="setup-fields">{fields(SURFACE_FIELDS, constraints='step="1" min="0"')}</div>
      <p class="path">Leave the surroundings level blank to use the target surface level.</p>''' if imported else ""
    wake = f'''
      <div class="setup-fields">{fields(WAKE_LENGTH, constraints='step="any" min="0"')}
        {fields(WAKE_LEVEL, constraints='step="1" min="0"')}</div>
      <p class="path">Set a wake length to refine downstream. The default wake level is 1.</p>''' if imported else ""
    wall = f'''
      <div class="setup-fields">{fields(WALL_DISTANCE, constraints='step="any" min="0"')}
        {fields(WALL_LEVEL, constraints='step="1" min="0"')}</div>
      <p class="path">Refine the mesh within this distance of the target wall. The default is the target surface level.</p>''' if imported else ""
    layer_open = " open" if any(values.get(key, "").strip() for key, _, _ in LAYER_COUNT + LAYER_FIELDS) else ""
    layers = f'''
      <details{layer_open}>
        <summary>Prism wall layers</summary>
        <div class="setup-fields">{fields(LAYER_COUNT, constraints='step="1" min="1"')}
          {fields(LAYER_FIELDS, constraints='step="any" min="0"')}</div>
        <p class="path">Add prism layers to the target walls. The default expansion ratio is 1.25.</p>
      </details>''' if imported else ""
    return f'''
    <nav class="case-nav" aria-label="Case navigation">{'<a href="/example">← Solved example</a>' if tower else '<a href="/">← Cases</a>'}</nav>
    <div class="intro detail-intro"><div><h1>{heading}</h1><p class="path">{setup_hint}</p></div></div>
    <nav class="setup-types" aria-label="Building geometry">
      <a href="/new"{' aria-current="page"' if not imported else ''}>Rectangular</a>
      <a href="/new-stl"{' aria-current="page"' if imported and not tower else ''}>Import STL</a>
      <a href="/new-tower"{' aria-current="page"' if tower else ''}>Tower example</a>
    </nav>
    <form action="{action}" method="post"{enctype} class="setup panel">
      <input type="hidden" name="token" value="{escape(token)}">
      {error_note}
      <label class="case-name">Case name<input name="name" required maxlength="128"
        value="{escape(values.get('name', ''))}"></label>
      {geometry}
      <fieldset><legend>Inlet conditions</legend><div class="setup-fields">{fields(WIND_FIELDS)}</div>
        <p class="path">Measure the incoming wind bearing clockwise from north. A 270° wind comes from the west.</p>
        <details class="air-setup"{air_open}>
          <summary>Ground and air properties</summary>
          <div class="setup-fields">{fields(AIR_FIELDS, constraints='step="any" min="0"')}</div>
          <p class="path">Leave the ground roughness blank to use the inlet roughness. Air density is used to calculate pressure and force.</p>
        </details>
        <details class="inlet-setup"{profile_open}>
          <summary>Measured inlet profile (optional)</summary>
          <label for="inlet-csv">Inlet profile CSV</label>
          <p class="path" id="inlet-csv-help">Start the CSV with <code>height_m,mean_speed_m_s</code>, then enter
            heights in metres and mean speeds in m/s. Use <code>k_m2_s2</code> for turbulent kinetic energy in m²/s².
            Speeds are scaled to match the reference speed at the reference height above.</p>
          <textarea id="inlet-csv" name="inlet_csv" rows="5" maxlength="{INLET_CSV_LIMIT}"
            spellcheck="false" aria-describedby="inlet-csv-help">{escape(inlet_csv)}</textarea>
        </details>
      </fieldset>
      <details class="solver-setup"{solver_open}>
        <summary>Mesh and solver settings</summary>
        <div class="setup-fields">{fields(SOLVER_FIELDS, constraints='step="1" min="1"')}{model_control}</div>
        {surfaces}
        {wake}
        {wall}
        {layers}
        <p class="path">Increase cells per building height for a finer base mesh. Set the MPI rank count for your system.</p>
      </details>
      <details class="solver-setup"{domain_open}>
        <summary>Computational domain</summary>
        <div class="setup-fields">{fields(DOMAIN_FIELDS, constraints='step="any" min="0"')}</div>
        <p class="path">H is the target building height. Measure the top clearance from the roof.</p>
      </details>
      <button class="primary" type="submit">Create case</button>
    </form>'''
