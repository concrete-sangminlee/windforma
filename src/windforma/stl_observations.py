"""Check declared pressure-observation metadata against the simulated case."""

from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path
import tomllib

from .config import Job


CP_DEFINITION = "mean_gauge_pressure_over_reference_dynamic_pressure"
COORDINATE_FRAME = "normalized_building_metres"


def check_observation_metadata(case: Path, path: Path, observations_sha256: str) -> dict:
    raw = path.read_bytes()
    manifest = tomllib.loads(raw.decode("utf-8"))
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise ValueError("use pressure observation metadata schema version 1")
    dataset = manifest.get("dataset")
    conditions = manifest.get("conditions")
    if not isinstance(dataset, dict) or not isinstance(conditions, dict):
        raise ValueError("observation metadata needs dataset and conditions tables")
    source = dataset.get("source")
    kind = dataset.get("kind")
    if not isinstance(source, str) or not source.strip() or kind not in ("wind_tunnel", "field", "synthetic"):
        raise ValueError("dataset needs a source citation and kind wind_tunnel, field or synthetic")
    if dataset.get("csv_sha256") != observations_sha256:
        raise ValueError("observation CSV does not match its declared checksum")
    geometry = sha256((case / "constant/triSurface/building.stl").read_bytes()).hexdigest()
    if conditions.get("canonical_stl_sha256") != geometry:
        raise ValueError("observation geometry checksum does not match the case")
    if (conditions.get("cp_definition") != CP_DEFINITION
            or conditions.get("coordinate_frame") != COORDINATE_FRAME):
        raise ValueError("observation metadata must declare mean gauge Cp and normalized building metres")
    wind = Job.read_case(case).wind
    angle = conditions.get("wind_from_deg")
    if (type(angle) not in (float, int) or not 0 <= angle < 360
            or not isclose(angle, wind.from_deg, rel_tol=0, abs_tol=1e-8)):
        raise ValueError("observation wind direction does not match the case")
    height = conditions.get("reference_height_m")
    if (type(height) not in (float, int) or not isfinite(height) or height <= 0
            or not isclose(height, wind.reference_height_m, rel_tol=1e-6)):
        raise ValueError("observation reference height does not match the case")
    return {
        "status": "declared_conditions_match", "source": source, "dataset_kind": kind,
        "metadata_sha256": sha256(raw).hexdigest(), "canonical_stl_sha256": geometry,
        "wind_from_deg": angle, "reference_height_m": height, "coordinate_frame": COORDINATE_FRAME,
        "cp_definition": CP_DEFINITION,
    }
