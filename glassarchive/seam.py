"""Two-capture vertical seam join with one through seam and source traceability.

The join keeps a single continuous vertical boundary on the shared panel grid.
Every composite pixel is copied from exactly one registered capture; positions
that neither capture measured stay explicitly missing. A painted cluster is
assigned to one capture and the seam is forced to one side of it.
"""

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw

from .colour import rgb_luma
from .registration import fit_registration
from .spatial import image_points, polygon_mask, read_polygon, warp
from .values import InputError, integer, member, rounded, sequence


@dataclass(frozen=True)
class RegisteredPair:
    matrix: np.ndarray
    info: dict
    rgb0: np.ndarray
    valid0: np.ndarray
    rgb1_warped: np.ndarray
    valid1: np.ndarray
    luma0: np.ndarray
    luma1: np.ndarray


def _polygon(payload, shape, label, minimum=3):
    points = image_points(payload, shape, label, minimum, 48)
    if len(points) < 3:
        raise InputError(f"{label} needs at least three vertices.")
    return points, polygon_mask(points, shape)


def register_pair(first, second, params):
    matrix, info = fit_registration(first, second, params)
    rgb0 = np.asarray(first.rgb, dtype=np.uint8)
    valid0 = np.asarray(first.valid, dtype=bool)
    channels = []
    warped_support = None
    for channel in range(3):
        plane, support = warp(second.rgb[..., channel].astype(float), second.valid, matrix, first.shape)
        channels.append(np.nan_to_num(np.rint(np.clip(plane, 0, 255)), nan=0.0).astype(np.uint8))
        warped_support = support
    rgb1 = np.stack(channels, axis=-1)
    valid1 = np.asarray(warped_support >= 0.98, dtype=bool)
    return RegisteredPair(
        matrix, info, rgb0, valid0, rgb1, valid1,
        np.where(valid0, rgb_luma(rgb0), np.nan), np.where(valid1, rgb_luma(rgb1), np.nan),
    )


def _cluster_assignment(params, shape):
    request = sequence(params.get("cluster_polygons", []), "Painted cluster polygons", 0, 8)
    if not request:
        return None, None, np.zeros(shape, dtype=bool), None
    source = member(params.get("cluster_source", "first"), ("first", "second"), "Cluster source capture")
    masks, points_all = [], []
    for body in request:
        points, mask = _polygon(body, shape, "Painted cluster polygon")
        masks.append(mask)
        points_all.append(points)
    cluster = np.logical_or.reduce(masks)
    columns = np.flatnonzero(cluster.any(axis=0))
    span = (int(columns.min()), int(columns.max()))
    return source, span, cluster, points_all


def _stroke_mask(payload, shape):
    if not payload:
        return np.zeros(shape, dtype=bool), []
    strokes = []
    masks = []
    width = max(1, int(round(shape[1] / 360)))
    for body in sequence(payload, "Fine brush strokes", 1, 12):
        points = image_points(body, shape, "Fine brush stroke", 2, 24)
        strokes.append(points)
        mask = np.zeros(shape, dtype=bool)
        segments = list(zip(points[:-1], points[1:])) or [(points[0], points[0])]
        for start, end in segments:
            steps = max(int(np.ceil(np.linalg.norm(end - start))), 1)
            for t in np.linspace(0, 1, steps):
                x, y = np.rint(start + t * (end - start)).astype(int)
                mask[max(0, y - width) : y + width + 1, max(0, x - width) : x + width + 1] = True
        masks.append(mask)
    return (np.logical_or.reduce(masks) if masks else np.zeros(shape, dtype=bool)), strokes


def _feasible_range(valid0, valid1, band, cluster, cluster_source):
    """Return seam x positions that always fall on mutually measured rows."""
    height, width = valid0.shape
    mutual = valid0 & valid1
    covered_rows = np.flatnonzero(mutual.any(axis=1))
    if covered_rows.size < 4:
        raise InputError("The registered captures share too few measured rows to place a vertical seam.")
    top, bottom = int(covered_rows.min()), int(covered_rows.max())
    # A seam at integer x assigns columns < x to the second capture (B) and
    # columns >= x to the first (A). Gap-free coverage needs x past A's leftmost
    # measured column and before B's rightmost measured column on every row.
    b_right = np.full(height, -1)
    a_left = np.full(height, width)
    for row in covered_rows:
        measured = np.flatnonzero(mutual[row])
        b_right[row] = measured.max()
        a_left[row] = measured.min()
    low = int(a_left[covered_rows].max())
    high = int(b_right[covered_rows].min())
    if low > high:
        raise InputError("The registered captures do not overlap strongly enough for a gap-free vertical seam.")
    band_columns = np.flatnonzero(band.any(axis=0))
    if band_columns.size:
        low = max(low, int(band_columns.min()))
        high = min(high, int(band_columns.max()))
    if cluster.any():
        cluster_columns = np.flatnonzero(cluster.any(axis=0))
        c_left, c_right = int(cluster_columns.min()), int(cluster_columns.max())
        # A seam at integer x assigns columns < x to the second capture and
        # columns >= x to the first. A first-capture cluster needs x <= c_left;
        # a second-capture cluster needs x > c_right.
        if cluster_source == "first":
            high = min(high, c_left)
        else:
            low = max(low, c_right + 1)
    if low > high:
        raise InputError("No seam position can keep the painted cluster on one side within the allowed band.")
    return low, high, top, bottom


def _candidate_table(pair, feasible, cluster_source, cluster_span, edge_mask):
    low, high, top, bottom = feasible
    luma0, luma1 = pair.luma0, pair.luma1
    valid0, valid1 = pair.valid0, pair.valid1
    height, width = valid0.shape
    rows = np.arange(top, bottom + 1)
    xs = np.arange(low, high + 1)
    # Brightness jump directly across each candidate boundary.
    left_luma = np.nan_to_num(luma1[rows][:, xs], nan=0.0)
    right_luma = np.nan_to_num(luma0[rows][:, xs], nan=0.0)
    jump = np.abs(right_luma - left_luma)
    smooth = np.mean(jump, axis=0)
    # Fine brush-stroke pixels that survive on the side kept by the cluster owner.
    # For a first-owned cluster the owner keeps columns >= x; second-owned keeps < x.
    edge_rows = np.flatnonzero(edge_mask.any(axis=1))
    detail = np.zeros(xs.size)
    if edge_rows.size:
        stroke_rows = edge_mask[edge_rows]
        keep_right = cluster_source != "second"  # default and first-owned keep columns >= x
        for k, x in enumerate(xs):
            detail[k] = stroke_rows[:, x:].sum() if keep_right else stroke_rows[:, :x].sum()
    kept = np.zeros(xs.size)
    if cluster_span is not None:
        c_left, c_right = cluster_span
        owner = valid0 if cluster_source == "first" else valid1
        owner_total = int(np.count_nonzero(owner[:, c_left : c_right + 1]))
        for k, x in enumerate(xs):
            if cluster_source == "first":
                # First capture keeps columns >= x inside the cluster span.
                kept[k] = np.count_nonzero(owner[:, max(c_left, x) : c_right + 1])
            else:
                # Second capture keeps columns < x inside the cluster span.
                kept[k] = np.count_nonzero(owner[:, c_left : min(c_right + 1, x)])
        kept /= max(1, owner_total)
    mutual = valid0 & valid1
    table = []
    for k, x in enumerate(xs):
        left = int(np.count_nonzero(valid1[:, :x]))
        right = int(np.count_nonzero(valid0[:, x:]))
        table.append({
            "seam_x": int(x), "seam_smoothness": rounded(float(smooth[k]), 5),
            "edge_pixels_kept": int(detail[k]), "cluster_kept_fraction": rounded(float(kept[k]), 4),
            "second_capture_pixels": left, "first_capture_pixels": right,
            "overlap_pixels": int(np.count_nonzero(mutual)),
        })
    smooth_rank = int(np.argmin(smooth))
    if cluster_span is not None and kept.max() > 0:
        # First retain the cluster owner's original pixels, then keep the marked
        # brush-stroke edge beside the seam, using smoothness only as a tie-break.
        detail_rank = int(np.argmax(np.round(kept, 6) * 100000.0 + detail * 100.0 - smooth))
    else:
        detail_rank = int(np.argmax(detail * 1000.0 - smooth))
    return table, smooth_rank, detail_rank


def _compose(pair, seam_x, top, bottom):
    height, width = pair.valid0.shape
    columns = np.arange(width)
    use_second = np.broadcast_to(columns[None, :] < seam_x, (height, width))
    source = np.where(use_second, 2, 1).astype(np.int32)
    rgb = np.where(use_second[..., None], pair.rgb1_warped, pair.rgb0)
    chosen_valid = np.where(use_second, pair.valid1, pair.valid0)
    support = chosen_valid
    luma = np.where(use_second, pair.luma1, pair.luma0)
    luma = np.where(support, luma, np.nan)
    seam = np.zeros((height, width), dtype=bool)
    seam[top : bottom + 1, seam_x] = True
    missing = ~support
    only_first = pair.valid0 & ~pair.valid1
    only_second = pair.valid1 & ~pair.valid0
    uncovered = ~(pair.valid0 | pair.valid1)
    return rgb, luma, support, source, seam, missing, only_first, only_second, uncovered


def seam_join(first, second, params):
    scale = first.metadata.mm_per_pixel
    if abs(second.metadata.mm_per_pixel / scale - 1.0) > 0.02:
        raise InputError("The two photographs need matching millimetres-per-pixel scales for a seam join.")
    pair = register_pair(first, second, params)
    shape = pair.valid0.shape
    band_points, band = read_polygon(params.get("band_polygon"), shape)
    if not params.get("band_polygon"):
        band = (pair.valid0 | pair.valid1)
    cluster_source, cluster_span, cluster_mask, cluster_points = _cluster_assignment(params, shape)
    edge_mask, edge_strokes = _stroke_mask(params.get("brush_strokes"), shape)
    feasible = _feasible_range(pair.valid0, pair.valid1, band, cluster_mask, cluster_source)
    low, high, top, bottom = feasible
    table, smooth_rank, detail_rank = _candidate_table(
        pair, feasible, cluster_source, cluster_span, edge_mask
    )
    smooth_choice = table[smooth_rank]
    detail_choice = table[detail_rank]
    requested = params.get("candidate", "smooth")
    member(requested, ("smooth", "detail", "manual"), "Seam candidate")
    if requested == "manual":
        seam_x = integer(params.get("seam_x"), "Manual seam column", low, high)
        chosen_kind = "manual"
        chosen = next(row for row in table if row["seam_x"] == seam_x)
    elif requested == "detail":
        seam_x, chosen, chosen_kind = detail_choice["seam_x"], detail_choice, "detail"
    else:
        seam_x, chosen, chosen_kind = smooth_choice["seam_x"], smooth_choice, "smooth"
    rgb, luma, support, source, seam, missing, only_first, only_second, uncovered = _compose(pair, seam_x, top, bottom)
    warnings = []
    if first.metadata.light_mode != second.metadata.light_mode:
        warnings.append("The two captures were not recorded under the same illumination mode.")
    if first.metadata.stage != second.metadata.stage:
        warnings.append("The two captures were not recorded at the same treatment stage.")
    info = pair.info
    registration = {
        "model": info.get("model"), "rms_px": info.get("rms_px"),
        "inliers": int(info.get("inliers") or 0), "design_condition": info.get("design_condition"),
        "shift_x": float(pair.matrix[0, 2]), "shift_y": float(pair.matrix[1, 2]),
    }
    report = {
        "title": "Two-photograph vertical seam join",
        "statistics": {
            "seam_column": int(seam_x), "seam_top_row": int(top), "seam_bottom_row": int(bottom),
            "seam_rows": int(bottom - top + 1), "chosen_candidate": chosen_kind,
            "first_capture_pixels": chosen["first_capture_pixels"],
            "second_capture_pixels": chosen["second_capture_pixels"],
            "missing_pixels": int(missing.sum()),
            "first_only_pixels": int(only_first.sum()), "second_only_pixels": int(only_second.sum()),
            "uncovered_pixels": int(uncovered.sum()),
            "seam_smoothness": chosen["seam_smoothness"], "edge_pixels_kept": chosen["edge_pixels_kept"],
            "allowed_seam_min": int(low), "allowed_seam_max": int(high),
        },
        "matrix": pair.matrix.tolist(), "registration": registration,
        "annotation": band_points.tolist(),
        "cluster_polygons": [group.tolist() for group in cluster_points] if cluster_points else [],
        "brush_strokes": [stroke.tolist() for stroke in edge_strokes],
        "cluster_source": cluster_source, "candidates": [
            {"label": "smooth", **smooth_choice}, {"label": "detail", **detail_choice},
        ],
        "warnings": warnings,
        "legend": "Each composite pixel is copied from one registered capture. Missing checkers mark positions with no measured evidence in either photograph.",
    }
    arrays = {
        "main": luma, "support": support, "source": source, "seam": seam, "missing": missing,
        "first_only": only_first, "second_only": only_second, "uncovered": uncovered,
        "cluster": cluster_mask, "band": band,
    }
    return report, arrays, pair, rgb


def join_operation(first, second, params):
    report, arrays, _pair, _rgb = seam_join(first, second, params)
    return report, arrays


def composite_rgb(pair, arrays):
    """Rebuild the exact joined RGB from registered captures and source plane."""
    height, width = pair.valid0.shape
    source = np.asarray(arrays["source"])
    chosen = np.where(source[..., None] == 2, pair.rgb1_warped, pair.rgb0)
    rgb = np.asarray(chosen, dtype=np.uint8).copy()
    # Missing evidence keeps the established dark checker convention.
    missing = ~np.asarray(arrays["support"], dtype=bool)
    yy, xx = np.indices((height, width))
    half = ((xx // 5 + yy // 5) % 2) != 0
    rgb[missing & half] = (71, 77, 82)
    rgb[missing & ~half] = (42, 49, 58)
    return rgb


def annotated_join(pair, arrays, *, show_seam=True, show_band=False, show_cluster=False):
    from io import BytesIO

    rgb = composite_rgb(pair, arrays)
    image = Image.fromarray(rgb)
    draw = ImageDraw.Draw(image)
    if show_band and "band" in arrays:
        band = np.asarray(arrays["band"])
        cols = np.flatnonzero(band.any(axis=0))
        if cols.size:
            draw.rectangle((int(cols.min()), 0, int(cols.max()), rgb.shape[0] - 1), outline=(255, 214, 90), width=2)
    if show_cluster and "cluster" in arrays:
        cluster = np.asarray(arrays["cluster"])
        cols = np.flatnonzero(cluster.any(axis=0))
        rows = np.flatnonzero(cluster.any(axis=1))
        if cols.size and rows.size:
            draw.rectangle((int(cols.min()), int(rows.min()), int(cols.max()), int(rows.max())),
                           outline=(120, 235, 170), width=2)
    if show_seam:
        seam = np.asarray(arrays["seam"])
        seam_cols = np.flatnonzero(seam.any(axis=0))
        seam_rows = np.flatnonzero(seam.any(axis=1))
        if seam_cols.size and seam_rows.size:
            x = int(seam_cols[0])
            draw.line((x, int(seam_rows.min()), x, int(seam_rows.max())), fill=(255, 92, 92), width=2)
    output = BytesIO()
    image.save(output, format="PNG", optimize=False)
    return output.getvalue()
