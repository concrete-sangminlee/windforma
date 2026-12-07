from functools import cache
from hashlib import sha256
from importlib.resources import files


ASSETS = files("windforma").joinpath("workspace_assets")
STATIC_TYPES = {
    "drift-check.css": "text/css; charset=utf-8",
    "wind-coherence.js": "text/javascript; charset=utf-8",
    "wind-probe-a.csv": "text/csv; charset=utf-8",
    "wind-probe-b.csv": "text/csv; charset=utf-8",
    "wind-record.js": "text/javascript; charset=utf-8",
    "wind-record.csv": "text/csv; charset=utf-8",
    "workspace.css": "text/css; charset=utf-8",
    "workspace.js": "text/javascript; charset=utf-8",
    "shape.js": "text/javascript; charset=utf-8",
    "history.js": "text/javascript; charset=utf-8",
    "force-spectrum.js": "text/javascript; charset=utf-8",
    "validation.js": "text/javascript; charset=utf-8",
    "example-scene.webp": "image/webp",
}


@cache
def static_asset(name: str) -> tuple[bytes, str]:
    if name not in STATIC_TYPES:
        raise ValueError("unknown workspace asset")
    content = ASSETS.joinpath(name).read_bytes()
    return content, sha256(content).hexdigest()[:16]


def static_url(name: str) -> str:
    _, version = static_asset(name)
    return f"/{name}?v={version}"
