"""Inspect a single TPU MATLAB record in its original coordinate system."""

from hashlib import file_digest
from math import isfinite
from pathlib import Path


FAMILIES = ("high-rise", "isolated-low-rise", "surrounded-low-rise")
ANGLES = {
    "high-rise": "Wind_direction_angle",
    "isolated-low-rise": "Wind_direction_angle",
    "surrounded-low-rise": "Wind_azimuth",
}
FIELDS = (
    "Building_breadth", "Building_depth", "Building_height", "Location_of_measured_points",
    "Roof_pitch", "Roof_type", "Sample_frequency", "Sample_period", "Uh_AverageWindSpeed",
    "Wind_direction_angle", "Wind_azimuth", "Wind_pressure_coefficients",
)


def inspect_tpu_mat(path: Path, family: str) -> dict:
    if family not in FAMILIES:
        raise ValueError("choose a supported TPU dataset family")
    try:
        import numpy as np
        from scipy.io import loadmat
        from scipy.io.matlab import MatReadError
    except ImportError as error:
        raise ValueError("install windforma[tpu] to read TPU MATLAB files") from error

    with path.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        try:
            fields = loadmat(stream, variable_names=FIELDS, verify_compressed_data_integrity=True)
        except (TypeError, ValueError, NotImplementedError, IndexError, OSError, MatReadError) as error:
            raise ValueError("expected a readable MATLAB v5–v7.2 pressure record") from error

    def numeric(name):
        value = fields.get(name)
        if value is None or getattr(value.dtype, "kind", None) not in "fiu":
            raise ValueError(f"{name} must contain real numbers")
        return value

    def scalar(name, *, required=True, positive=False):
        if not required and name not in fields:
            return None
        value = numeric(name)
        if value.size != 1:
            raise ValueError(f"{name} must be a scalar")
        result = float(value.item())
        if not isfinite(result) or (positive and result <= 0):
            raise ValueError(f"{name} has an invalid value")
        return result

    locations = numeric("Location_of_measured_points")
    values = numeric("Wind_pressure_coefficients")
    if (
        locations.ndim != 2 or locations.shape[0] != 4 or locations.shape[1] == 0
        or values.ndim != 2 or values.shape[0] < 2 or values.shape[1] != locations.shape[1]
    ):
        raise ValueError("expected four tap metadata rows and a samples-by-taps pressure matrix")
    if not np.isfinite(locations).all():
        raise ValueError("tap metadata contains a non-finite value")
    x_coordinates, y_coordinates, ids, faces = locations
    if (
        np.any(ids != np.floor(ids)) or np.any(ids <= 0) or np.unique(ids).size != ids.size
        or np.any(faces != np.floor(faces)) or np.any(faces <= 0)
    ):
        raise ValueError("tap IDs must be distinct positive integers and face IDs must be positive integers")

    frequency = scalar("Sample_frequency", positive=True)
    period = scalar("Sample_period", positive=True)
    angle = scalar(ANGLES[family])
    dimensions = {key: scalar(f"Building_{key}", positive=True) for key in ("breadth", "depth", "height")}
    roof = fields.get("Roof_type")
    if roof is not None and (roof.dtype.kind not in "US" or roof.size != 1 or not str(roof.item()).strip()):
        raise ValueError("Roof_type must be a single label")

    # Operate in the MAT storage order and bound the temporary float64 deviations
    # to a small group of taps. The source matrix stays in its original dtype.
    taps = []
    for start in range(0, values.shape[1], 32):
        stop = min(start + 32, values.shape[1])
        block = values[:, start:stop]
        if not np.isfinite(block).all():
            raise ValueError("pressure matrix contains a non-finite value")
        with np.errstate(over="ignore", invalid="ignore"):
            means = block.mean(axis=0, dtype=np.float64)
            deviations = block - means
            sigma = np.sqrt(np.einsum("ij,ij->j", deviations, deviations) / block.shape[0])
        if not np.isfinite(means).all() or not np.isfinite(sigma).all():
            raise ValueError("pressure statistics exceed the supported numeric range")
        for index, mean, rms, minimum, maximum in zip(
            range(start, stop), means, sigma, block.min(axis=0), block.max(axis=0), strict=True,
        ):
            taps.append({
                "tap_id": int(ids[index]), "face_id": int(faces[index]),
                "native_x": float(x_coordinates[index]), "native_y": float(y_coordinates[index]),
                "mean_cp": float(mean), "rms_fluctuation_cp": float(rms),
                "sample_min_cp": float(minimum), "sample_max_cp": float(maximum),
            })
    return {
        "schema_version": 1, "kind": "tpu_pressure_record_statistics", "dataset_family": family,
        "file_name": path.name, "file_sha256": digest,
        "building_native_units": dimensions, "tap_coordinates": "original_TPU_surface_layout",
        "wind_angle_native_deg": angle, "wind_angle_field": ANGLES[family],
        "roof_type": str(roof.item()).strip() if roof is not None else None,
        "roof_pitch_native": scalar("Roof_pitch", required=False),
        "roof_reference_speed_native": scalar("Uh_AverageWindSpeed", required=False, positive=True),
        "sample_frequency_hz": frequency, "reported_sample_period_s": period,
        "sample_count": values.shape[0], "tap_count": len(taps),
        "record_length_at_sample_frequency_s": values.shape[0] / frequency, "taps": taps,
    }
