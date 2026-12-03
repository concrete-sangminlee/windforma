"""Sample the solved empty-domain ABL at wind-aligned vertical stations."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import subprocess
import tempfile

from .case import write_foam
from .config import Job
from .domain_diagnostics import domain_bounds
from .ground_map import terrain_identity
from .mesh import foam_vector
from .runner import foam_command


def probe_locations(job: Job, bounds, fractions: list[float], heights: list[float]) -> list[tuple]:
    lower, upper = bounds
    if (not fractions or not all(isfinite(v) and 0 < v < 1 for v in fractions)
            or len(set(fractions)) != len(fractions)):
        raise ValueError("station fractions must be distinct and strictly between zero and one")
    if (not heights or not all(isfinite(v) and lower[2] < v < upper[2] for v in heights)
            or len(set(heights)) != len(heights)):
        raise ValueError("probe heights must be distinct and strictly inside the vertical domain")
    dx, dy = job.wind.direction
    upstream, downstream = [], []
    for axis, component in enumerate((dx, dy)):
        if component:
            limits = sorted((lower[axis] / component, upper[axis] / component))
            upstream.append(limits[0])
            downstream.append(limits[1])
    start, end = max(upstream), min(downstream)
    return [((start + fraction * (end - start)) * dx,
             (start + fraction * (end - start)) * dy, height)
            for fraction in fractions for height in heights]


def read_probe_row(path: Path, iteration: int, count: int, components: int) -> list[float]:
    for line in path.read_text(encoding="ascii").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        time, *values = map(float, line.replace("(", " ").replace(")", " ").split())
        if time == iteration:
            if len(values) != count * components or any(not isfinite(value) or abs(value) >= 1e299
                                                       for value in values):
                raise ValueError(f"invalid or out-of-mesh probe results in {path}")
            return values
    raise ValueError(f"missing probe results at iteration {iteration} in {path}")


def sample_volume_fields(case: Path, iteration: int, locations: list[tuple],
                         fields: dict[str, int], launcher: str | None) -> tuple[dict, str]:
    field_names = " ".join(fields)
    with tempfile.TemporaryDirectory(prefix="windformaProbe", dir=case) as temporary:
        path = Path(temporary)
        name = path.name.replace("-", "_")
        dictionary = path / "probeDict"
        points = "\n".join(foam_vector(point) for point in locations)
        write_foam(dictionary, f"""
functions
{{
    {name}
    {{
        type probes;
        libs (sampling);
        fields ({field_names});
        interpolationScheme cellPoint;
        probeLocations
        (
            {points}
        );
    }}
}}""")
        command = foam_command(case, [
            "postProcess", "-latestTime", "-fields", f"({field_names})",
            "-dict", dictionary.relative_to(case).as_posix(),
        ], launcher)
        output = case / "postProcessing" / name
        completed = subprocess.run(command, cwd=case, capture_output=True, text=True)
        if completed.returncode or not output.is_dir():
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise ValueError(f"OpenFOAM probes produced no usable output: {detail[-3000:]}")
        (output / "postProcess.log").write_text(completed.stdout + completed.stderr, encoding="utf-8")
        (output / "probeDict").write_bytes(dictionary.read_bytes())
        results = {}
        for field, components in fields.items():
            paths = list(output.glob(f"*/{field}"))
            if len(paths) != 1:
                raise ValueError(f"expected one {field} probe result file in {output}")
            results[field] = read_probe_row(paths[0], iteration, len(locations), components)
    return results, output.relative_to(case).as_posix()


def sample_empty_abl(case: Path, fractions: list[float], heights: list[float],
                     launcher: str | None) -> dict:
    case = case.resolve()
    if not (case / ".windforma-empty-abl").is_file():
        raise ValueError("ABL sampling requires a case created by run-abl")
    job = Job.read_case(case)
    identity = terrain_identity(case, json.loads((case / "abl-summary.json").read_bytes()))
    iteration = job.solver.iterations
    bounds = domain_bounds((case / "log.checkMesh").read_text(encoding="utf-8"))
    locations = probe_locations(job, bounds, fractions, heights)
    fields, output = sample_volume_fields(case, iteration, locations, {"U": 3, "k": 1, "epsilon": 1}, launcher)
    u, k, eps = (fields[field] for field in ("U", "k", "epsilon"))

    samples = []
    for i, (x, y, z) in enumerate(locations):
        samples.append({
            "station_fraction": fractions[i // len(heights)],
            "xyz_m": (x, y, z),
            "velocity_xyz_m_s": u[3 * i:3 * i + 3],
            "k_m2_s2": k[i],
            "epsilon_m2_s3": eps[i],
        })
    return {
        "schema_version": 1, "kind": "empty_abl_probes",
        "iteration": iteration, "raw_output": output,
        **({"ground_roughness_identity": identity} if identity else {}),
        "inputs_sha256": sha256((case / "inputs.json").read_bytes()).hexdigest(),
        "samples": samples,
    }
