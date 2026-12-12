"""Collect a project response model and keep its verified inputs with the solved case."""

from errno import EEXIST, ENOTEMPTY
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from .building_response import read_model

STORE = "building-responses"
MAX_NODES = 128
MAX_NODE_SAMPLES = 64000
RECORD = "building-response.json"
MODEL = "response-model.json"
LOADS = "story-loads.csv"
SCHEDULE = "node-schedule.csv"
HISTORY = "response-history.csv"
INPUT_HASHES = {MODEL: "model", LOADS: "structural_csv", SCHEDULE: "schedule_csv"}
FIELDS = (
    ("young", "Young’s modulus (GPa)", ""),
    ("ix", "Second moment about X (m⁴)", ""),
    ("iy", "Second moment about Y (m⁴)", ""),
    ("damping", "First-mode damping (%)", "2"),
    ("ramp", "Time to full load (s)", "0.5"),
    ("duration", "Record duration (s)", "4"),
    ("steps", "Coarse time steps", "400"),
)


def response_url(name, key=None, **options):
    query = {"name": name}
    if key is not None:
        query["result"] = key
    return "/building-response?" + urlencode({**query, **options})


def setup_form(name, key, token, stories, values=None, error="", *, variant=False, embedded=False):
    values = values or {}

    def field(name, label, default=""):
        step = "1" if name == "steps" else "any"
        return (f'<label>{escape(label)}<input name="{name}" type="number" step="{step}" required '
                f'value="{escape(values.get(name, default))}"></label>')

    note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    key_field = "baseline" if variant else "key"
    button = "Calculate and compare" if variant else "Calculate building response"
    masses = "".join(field(f"mass_{i}", f'{s["id"]} · {s["node_xyz_m"][2]:g} m · mass (t)') for i, s in enumerate(stories))
    shell = 'class="setup">' if embedded else 'class="panel setup"><h2>Building response model</h2>'
    return f'''<form method="post" action="/building-response" {shell}
    <p>Enter the stiffness and lumped masses for this case.
    All signed loads rise together to full strength, then hold. The reference beam has a fixed base and two independent bending planes.</p>
    {note}<input type="hidden" name="name" value="{escape(name)}"><input type="hidden" name="{key_field}" value="{escape(key)}">
    <input type="hidden" name="token" value="{escape(token)}">
    <fieldset><legend>Beam stiffness</legend><div class="setup-fields">{"".join(field(*f) for f in FIELDS[:3])}</div></fieldset>
    <fieldset><legend>Damping and load history</legend><div class="setup-fields">{"".join(field(*f) for f in FIELDS[3:])}</div></fieldset>
    <fieldset><legend>Attachment masses</legend>
      <label class="fill-all">Same mass at every node (t)<input type="number" step="any" min="0" data-fill-all="mass_"></label>
      <div class="setup-fields">{masses}</div></fieldset>
    <button class="primary" type="submit">{button}</button>
    <p class="path">Requires the structural extra. Results and replay inputs are saved with the case.</p></form>'''


def variant_stories(record):
    return [{"id": s["id"], "node_xyz_m": [*record["base_xyz_m"][:2], s["z_m"]]}
            for s in record["axes"]["x"]["stories"]]


def variant_values(model, stories):
    values = {"young": model["youngs_modulus_pa"] / 1e9, "ix": model["inertia_about_x_m4"],
              "iy": model["inertia_about_y_m4"], "damping": model["first_mode_damping_ratio"] * 100,
              "ramp": model["ramp_s"], "duration": model["duration_s"], "steps": model["coarse_steps"]}
    values.update({f"mass_{i}": model["mass_kg_by_story"][s["id"]] / 1000 for i, s in enumerate(stories)})
    return {k: str(v) for k, v in values.items()}


def model_bytes(values, stories):
    try:
        model = {
            "schema_version": 1, "youngs_modulus_pa": float(values["young"]) * 1e9,
            "inertia_about_x_m4": float(values["ix"]), "inertia_about_y_m4": float(values["iy"]),
            "mass_kg_by_story": {row["id"]: float(values[f"mass_{i}"]) * 1000 for i, row in enumerate(stories)},
            "first_mode_damping_ratio": float(values["damping"]) / 100, "ramp_s": float(values["ramp"]),
            "duration_s": float(values["duration"]), "coarse_steps": int(values["steps"]),
        }
    except (ValueError, KeyError, OverflowError) as error:
        raise ValueError("Enter a number for each model input and mass, and a whole number of coarse steps.") from error
    raw = (json.dumps(model, indent=2) + "\n").encode()
    read_model(raw, [s["id"] for s in stories])
    if len(stories) > MAX_NODES or len(stories) * (2 * model["coarse_steps"] + 1) > MAX_NODE_SAMPLES:
        raise ValueError("The workspace supports up to 128 nodes and 64,000 node-time samples per axis. Use the CLI for larger models.")
    return raw


def saved_root(case):
    root = case / STORE
    if root.is_symlink():
        raise ValueError("The response folder must be inside the project case.")
    return root


def saved_folder(case, key):
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Unknown response record.")
    root = saved_root(case)
    path = next((entry for entry in root.iterdir() if entry.name == key), None)
    if path is None or path.is_symlink() or not path.is_dir():
        raise FileNotFoundError("This saved response is unavailable.")
    return path


def read_saved_file(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError("A saved response file is missing.")
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("A saved response file differs from its verification fingerprint.")
    return data


def run_project_response(case, loads, schedule, model, source_digest, *, expected_sources=None):
    root = saved_root(case)
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=".calculating-") as directory:
        staging = Path(directory)
        for filename, raw in ((MODEL, model), (LOADS, loads), (SCHEDULE, schedule)):
            (staging / filename).write_bytes(raw)
        process = subprocess.run(
            [sys.executable, "-m", "windforma", "verify-building-response", "--case", str(case.resolve()),
             "--loads", str(staging / LOADS), "--schedule", str(staging / SCHEDULE), "--model", str(staging / MODEL)],
            capture_output=True,
        )
        if process.returncode not in (0, 2):
            details = process.stderr.decode(errors="replace").splitlines()
            raise ValueError(next((line.removeprefix("windforma: ") for line in details if line.startswith("windforma: ")),
                                  "OpenSees could not complete the building response."))
        report = json.loads(process.stdout)
        if report["sha256"]["source_summary"] != source_digest:
            raise ValueError("The pressure case has changed. Calculate the story loads again.")
        if expected_sources and any(report["sha256"][k] != digest for k, digest in expected_sources.items() if k != "model"):
            raise ValueError("The project inputs have changed since this model was saved. Calculate the story loads again.")
        key = sha256(process.stdout).hexdigest()
        (staging / RECORD).write_bytes(process.stdout)
        try:
            staging.rename(root / key)
        except OSError as error:
            if error.errno not in (EEXIST, ENOTEMPTY):
                raise
            existing = saved_folder(case, key)
            read_saved_file(existing / RECORD, key)
            for filename, digest_name in INPUT_HASHES.items():
                read_saved_file(existing / filename, report["sha256"][digest_name])
    return key


def saved_models(case):
    root = saved_root(case)
    if not root.is_dir():
        return []
    rows = []
    for entry in root.iterdir():
        if not re.fullmatch(r"[0-9a-f]{64}", entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        path = entry / MODEL
        if path.is_symlink() or not path.is_file():
            continue
        try:
            model = json.loads(path.read_bytes())
            mass = sum(model["mass_kg_by_story"].values()) / 1000
            label = (f'{model["youngs_modulus_pa"] / 1e9:g} GPa · Iₓ {model["inertia_about_x_m4"]:g} / '
                     f'Iᵧ {model["inertia_about_y_m4"]:g} m⁴ · {mass:g} t · {entry.name[:10]}')
            rows.append((entry.stat().st_mtime_ns, entry.name, label))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return [(key, label) for _, key, label in sorted(rows, reverse=True)]


def saved_links(case, name):
    models = saved_models(case)
    if not models:
        return ""
    rows = "".join(f'<li><a href="{escape(response_url(name, key))}">{escape(label)}</a></li>' for key, label in models)
    controls = ""
    if len(models) > 1:
        def choices(selected):
            return "".join(f'<option value="{key}"{" selected" if key == selected else ""}>{escape(label)}</option>'
                           for key, label in models)

        controls = f'''<form class="filters" action="/compare-building-responses" method="get">
        <input type="hidden" name="name" value="{escape(name)}">
        <label for="compare-baseline">Baseline model</label><select id="compare-baseline" name="baseline">{choices(models[1][0])}</select>
        <label for="compare-candidate">Candidate model</label><select id="compare-candidate" name="candidate">{choices(models[0][0])}</select>
        <button type="submit">Compare saved models</button></form>'''
    return f'<section class="panel"><h2>Saved building responses</h2><ul>{rows}</ul>{controls}</section>'
