"""Point and short-transect readbacks against a saved single-seam join."""

import numpy as np

from .colour import rgb_lab
from .seam import register_pair
from .spatial import along_line
from .store import unpack_arrays
from .values import InputError, integer, rounded, value_range


def _joined_frames(store, result):
    if result.operation != "seam-join":
        raise InputError("This readback is only available for a vertical seam join.")
    handles = store.verify_result_sources(result)
    frames = [store.load_frame(handle) for handle in handles]
    pair = register_pair(frames[0], frames[1], result.params)
    arrays = unpack_arrays(store.blobs.read(result.array_hash, 35 * 1024**2))
    names = [handle.measurement.name for handle in handles]
    return frames, pair, arrays, names


def _native_for(source_id, x, y, pair):
    """Return native capture coordinates for a panel-grid pixel centre."""
    if source_id == 1:
        return int(round(x)), int(round(y))
    inverse = np.linalg.inv(pair.matrix)
    native = np.einsum("jk,k->j", inverse[:, :2], np.array([x, y], dtype=float)) + inverse[:, 2]
    return float(native[0]), float(native[1])


def point_readback(store, result, x, y):
    frames, pair, arrays, names = _joined_frames(store, result)
    height, width = arrays["main"].shape
    col = integer(x, "Pixel column", 0, width - 1)
    row = integer(y, "Pixel row", 0, height - 1)
    source_id = int(arrays["source"][row, col])
    present = bool(arrays["support"][row, col])
    seam_x = int(result.report["statistics"]["seam_column"])
    if not present:
        return {
            "x": col, "y": row, "status": "missing",
            "message": "No measured evidence in either capture at this panel coordinate.",
            "first_valid": bool(pair.valid0[row, col]), "second_valid": bool(pair.valid1[row, col]),
            "seam_column": seam_x,
        }
    native_x, native_y = _native_for(source_id, col, row, pair)
    rgb = pair.rgb0 if source_id == 1 else pair.rgb1_warped
    native_rgb = [int(v) for v in rgb[row, col]]
    lab = [rounded(float(v), 2) for v in rgb_lab(rgb)[row, col]]
    return {
        "x": col, "y": row, "status": "measured", "source_index": source_id,
        "source_capture": names[source_id - 1], "native_x": native_x, "native_y": native_y,
        "native_rgb": native_rgb, "native_lab": lab, "seam_column": seam_x,
        "within_cluster": bool(arrays["cluster"][row, col]),
    }


def transect_readback(store, result, points):
    frames, pair, arrays, names = _joined_frames(store, result)
    if len(points) != 2:
        raise InputError("Mark the two ends of one short horizontal transect.")
    height, width = arrays["main"].shape
    for px, py in points:
        if not (0 <= px <= width - 1 and 0 <= py <= height - 1):
            raise InputError("The transect endpoints must lie on the panel grid.")
    mm = frames[0].metadata.mm_per_pixel
    spacing = value_range(result.params.get("transect_spacing_mm", mm), "Transect spacing", 0.001, 50)
    line = along_line(np.asarray(points, dtype=float), spacing / mm, mm, max_samples=3500)
    source = arrays["source"]
    support = arrays["support"]
    stations = []
    for (px, py), distance in zip(line.pixels, line.distances, strict=True):
        col, row = int(round(px)), int(round(py))
        col = min(max(col, 0), width - 1)
        row = min(max(row, 0), height - 1)
        owner = int(source[row, col])
        native_x, native_y = _native_for(owner, col, row, pair)
        stations.append({
            "x": col, "y": row, "offset_mm": rounded(distance, 4),
            "source_index": owner if bool(support[row, col]) else 0,
            "source_capture": names[owner - 1] if bool(support[row, col]) else "missing evidence",
            "native_x": rounded(native_x, 2), "native_y": rounded(native_y, 2),
            "measured": bool(support[row, col]),
        })
    measured = [station for station in stations if station["measured"]]
    owners = {station["source_index"] for station in measured}
    ranges = []
    if measured:
        start = measured[0]
        previous_owner = start["source_index"]
        previous = start
        for station in measured[1:]:
            if station["source_index"] != previous_owner:
                ranges.append({
                    "source_index": previous_owner,
                    "source_capture": previous["source_capture"],
                    "start_mm": start["offset_mm"], "finish_mm": previous["offset_mm"],
                    "native_start": [start["native_x"], start["native_y"]],
                    "native_finish": [previous["native_x"], previous["native_y"]],
                })
                start, previous_owner = station, station["source_index"]
            previous = station
        ranges.append({
            "source_index": previous_owner, "source_capture": previous["source_capture"],
            "start_mm": start["offset_mm"], "finish_mm": previous["offset_mm"],
            "native_start": [start["native_x"], start["native_y"]],
            "native_finish": [previous["native_x"], previous["native_y"]],
        })
    same_source = len(owners) == 1
    return {
        "title": "Seam join short transect", "stations": stations,
        "same_source_line": same_source,
        "line_status": "one original-capture measurement line" if same_source else "crosses the seam; ranges are listed per capture",
        "source_ranges": ranges,
        "missing_stations": sum(not station["measured"] for station in stations),
        "seam_column": int(result.report["statistics"]["seam_column"]),
    }
