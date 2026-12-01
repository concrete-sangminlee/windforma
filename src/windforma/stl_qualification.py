"""Evaluate an imported case against explicit project acceptance criteria."""

from hashlib import sha256
from math import isfinite
from pathlib import Path
import tomllib
from xml.etree.ElementTree import ParseError

from .abl_flux import audit_inlet_flux
from .boundary_flux import audit_open_boundary_flux
from .config import Job
from .stl_directional import stl_study_cases
from .stl_mesh_report import stl_mesh_report
from .stl_provenance import verify_stl_inputs
from .stl_summary import read_stl_summary
from .stl_yplus import audit_stl_yplus


MESH_LIMITS = {
    "max_volume_error_percent": ("<=", "volume_error_percent"),
    "max_aspect_ratio": ("<=", "max_aspect_ratio"),
    "max_non_orthogonality_deg": ("<=", "max_non_orthogonality_deg"),
    "minimum_layer_face_percent": (">=", "layer_face_percent"),
}
OPEN_BOUNDARY_LIMITS = {"max_native_imbalance_percent", "max_velocity_imbalance_percent"}
INLET_LIMITS = {
    "max_inlet_sampling_error_percent": "boundary_sampling_error_percent",
    "max_inlet_quadrature_error_percent": "face_centre_quadrature_error_percent",
}
ALLOWED = {
    "mesh": set(MESH_LIMITS),
    "solve": {"require_screening_passed"},
    "wall_y_plus": {"minimum", "maximum", "minimum_area_percent"},
    "flow_balance": OPEN_BOUNDARY_LIMITS | INLET_LIMITS.keys(),
}


def check_number(name: str, value, cap: float | None = None) -> float:
    if (type(value) not in (float, int) or not isfinite(value) or value < 0
            or (cap is not None and value > cap)):
        raise ValueError(f"{name} must be a finite nonnegative number" +
                         (f" no greater than {cap:g}" if cap is not None else ""))
    return value


def read_criteria(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    criteria = tomllib.loads(raw.decode("utf-8"))
    for name, settings in criteria.items():
        if name not in ALLOWED or not isinstance(settings, dict) or settings.keys() - ALLOWED[name]:
            raise ValueError(f"unknown or invalid qualification settings in {name!r}")
    for name, value in criteria.get("mesh", {}).items():
        check_number(f"mesh.{name}", value, 100 if name == "minimum_layer_face_percent" else None)
    for name, value in criteria.get("flow_balance", {}).items():
        check_number(f"flow_balance.{name}", value)
    require = criteria.get("solve", {}).get("require_screening_passed")
    if require is not None and type(require) is not bool:
        raise ValueError("solve.require_screening_passed must be a boolean")
    wall = criteria.get("wall_y_plus")
    if wall is not None:
        if wall.keys() != ALLOWED["wall_y_plus"]:
            raise ValueError("wall_y_plus requires minimum, maximum and minimum_area_percent")
        for name, value in wall.items():
            check_number(f"wall_y_plus.{name}", value, 100 if name == "minimum_area_percent" else None)
        if wall["minimum"] >= wall["maximum"]:
            raise ValueError("wall_y_plus requires an increasing range")
    if not (criteria.get("mesh") or require or wall or criteria.get("flow_balance")):
        raise ValueError("at least one qualification criterion is required")
    return criteria, sha256(raw).hexdigest()


def assessment(name: str, actual, comparator: str, limit) -> dict:
    if comparator == "<=":
        passed = actual is not None and actual <= limit
    elif comparator == ">=":
        passed = actual is not None and actual >= limit
    else:
        passed = actual == limit
    return {"criterion": name, "actual": actual, "comparator": comparator, "limit": limit, "passed": passed}


def assess_flow_balance(case: Path, limits: dict) -> list[dict]:
    verify_stl_inputs(case)
    actual = {}
    if limits.keys() & OPEN_BOUNDARY_LIMITS:
        flow = audit_open_boundary_flux(case)
        native = flow["native_phi"]
        actual.update({
            "max_native_imbalance_percent": None if native is None else native["imbalance_percent_of_net_inlet"],
            "max_velocity_imbalance_percent": flow["imbalance_percent_of_inflow"],
        })
    if limits.keys() & INLET_LIMITS.keys():
        inlet = audit_inlet_flux(case)
        actual.update({name: inlet[quantity] for name, quantity in INLET_LIMITS.items()})
    return [assessment(f"flow_balance.{name}", None if actual[name] is None else abs(actual[name]), "<=", value)
            for name, value in limits.items()]


def qualify_stl(case: Path, path: Path, yplus_surface: Path | None = None) -> dict:
    criteria, digest = read_criteria(path)
    checks = evaluate_stl_criteria(case, criteria, yplus_surface)
    return {"schema_version": 1, "kind": "imported_case_qualification", "criteria_sha256": digest,
            "criteria": criteria, "checks": checks, "passed": all(check["passed"] for check in checks)}


def evaluate_stl_criteria(case: Path, criteria: dict, yplus_surface: Path | None = None) -> list[dict]:
    checks = []
    mesh_limits = criteria.get("mesh")
    if mesh_limits:
        mesh = stl_mesh_report(case)
        layers = mesh["wall_layer_coverage"]
        actual = {
            "volume_error_percent": abs(mesh["removed_volume_error_percent"]),
            "max_aspect_ratio": mesh["mesh_quality"]["max_aspect_ratio"],
            "max_non_orthogonality_deg": mesh["mesh_quality"]["max_non_orthogonality_deg"],
            "layer_face_percent": None if layers is None else layers["last_reported_face_coverage_percent"],
        }
        for name, value in mesh_limits.items():
            comparator, field = MESH_LIMITS[name]
            checks.append(assessment(f"mesh.{name}", actual[field], comparator, value))
    if criteria.get("solve", {}).get("require_screening_passed"):
        report, _ = read_stl_summary(case, Job.read_case(case))
        status = report.get("quality", {}).get("status")
        checks.append(assessment("solve.screening_status", status, "==", "screening_checks_passed"))
    wall = criteria.get("wall_y_plus")
    if wall is not None:
        measured = audit_stl_yplus(case, wall["minimum"], wall["maximum"], yplus_surface)
        checks.append(assessment("wall_y_plus.minimum_area_percent", measured["wall_area_percent"]["within"],
                                 ">=", wall["minimum_area_percent"]))
    if criteria.get("flow_balance"):
        checks.extend(assess_flow_balance(case, criteria["flow_balance"]))
    return checks


def qualify_stl_study(study: Path, path: Path) -> dict:
    criteria, digest = read_criteria(path)
    directions = []
    for case, job in stl_study_cases(study):
        row = {"case": case.name, "wind_from_deg": job.wind.from_deg}
        try:
            checks = evaluate_stl_criteria(case, criteria)
        except (OSError, ValueError, OverflowError, ParseError) as error:
            row.update(status="evidence_unavailable", passed=False, diagnostic=str(error), checks=[])
        else:
            passed = all(check["passed"] for check in checks)
            row.update(status="passed" if passed else "limits_exceeded", passed=passed, checks=checks)
        directions.append(row)
    passed_count = sum(row["passed"] for row in directions)
    return {
        "schema_version": 1, "kind": "stl_study_qualification", "criteria_sha256": digest, "criteria": criteria,
        "directions": directions, "passed_count": passed_count, "passed": passed_count == len(directions),
    }
