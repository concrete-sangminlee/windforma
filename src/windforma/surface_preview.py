"""Sample wall pressure while a steady solve runs, for the live 3D preview."""

from math import ceil
from pathlib import Path
from shutil import rmtree


PREVIEW_FUNCTION = "surfacePreview"
PREVIEW_FOLDER = f"postProcessing/{PREVIEW_FUNCTION}"
PREVIEW_SAMPLES = 20


def preview_interval(iterations: int) -> int:
    return max(1, ceil(iterations / PREVIEW_SAMPLES))


def preview_function(patches: tuple[str, ...], iterations: int) -> str:
    surfaces = "".join(f"""            {patch}
            {{
                type patch;
                patches ({patch});
                interpolate false;
            }}
""" for patch in patches)
    return f"""
    {PREVIEW_FUNCTION}
    {{
        type surfaces;
        libs (sampling);
        writeControl timeStep;
        writeInterval {preview_interval(iterations)};
        surfaceFormat vtk;
        formatOptions
        {{
            vtk
            {{
                format ascii;
                legacy false;
            }}
        }}
        fields (p);
        interpolationScheme cell;
        surfaces
        {{
{surfaces}        }}
    }}
"""


def preview_folder(case: Path) -> Path | None:
    folder = case / PREVIEW_FOLDER
    try:
        if folder.is_symlink() or not folder.is_dir() or not folder.resolve().is_relative_to(case.resolve()):
            return None
    except OSError:
        return None
    return folder


def latest_preview(case: Path, completed: int | None) -> int | None:
    folder = preview_folder(case)
    if folder is None or not completed:
        return None
    try:
        names = [item.name for item in folder.iterdir()]
    except OSError:
        return None
    samples = [int(name) for name in names if name.isascii() and name.isdigit() and len(name) <= 12]
    return max((sample for sample in samples if 0 < sample <= completed), default=None)


def discard_previews(case: Path) -> None:
    folder = preview_folder(case)
    if folder is not None:
        rmtree(folder, ignore_errors=True)
