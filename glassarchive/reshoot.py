"""Reshoot planning and acceptance for a came gap that needs a supplementary frame.

The planner works entirely in the pixel grid of the old reflected-light plate.
Three placed locating tags define an affine return frame: their triangle must
contain the whole gap, and one fixed native camera frame must cover the gap and
a readable neighbourhood around every tag.  The uncertainty budget is a
worst-case propagation of the *declared* maximum localisation errors, so it is
valid even when a three-tag affine fit happens to have zero residuals.
"""

from itertools import combinations

import numpy as np

from .registration import fit_transform
from .spatial import apply_transform, image_points
from .values import InputError, mapping, rounded, sequence, value_range

MAX_CANDIDATES = 14
NEIGHBOURHOOD_DEFAULT = 10.0
NEIGHBOURHOOD_LIMIT = 60.0
DEFAULT_OLD_ERROR = 1.0
DEFAULT_NEW_ERROR = 1.5
DEFAULT_SCALE_TOLERANCE = 0.01
ERROR_LIMIT = 30.0
MIN_FRACTION_MARGIN = 0.005
STATUS_PENDING = "pending"
STATUS_ACCEPTED = "accepted"
PLAN_REASONS = ("precision", "margin")


# ---------------------------------------------------------------------------
# Input normalisation
# ---------------------------------------------------------------------------

def _point_list(payload, shape, label, minimum, maximum):
    return image_points(sequence(payload, label, minimum, maximum), shape, label, minimum, maximum)


def _tag_candidates(payload, shape):
    records = sequence(payload, "Placed locating tags", 3, MAX_CANDIDATES)
    points = []
    labels = []
    for index, record in enumerate(records):
        node = mapping(record, "Placed locating tag")
        position = image_points([node.get("point")], shape, f"Tag {index + 1} position", 1, 1)[0]
        label = str(node.get("label", f"T{index + 1}"))[:40]
        points.append(position)
        labels.append(label)
    if len({tuple(point) for point in points}) != len(points):
        raise InputError("Each placed locating tag needs a distinct position.")
    return np.asarray(points, dtype=float), labels


def _per_tag_errors(value, count, label, default):
    """Return one L-infinity per-axis bound for every tag."""
    if value is None:
        return [float(default)] * count
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        bound = value_range(value, label, 0.0, ERROR_LIMIT)
        return [bound] * count
    entries = sequence(value, label, count, count)
    bounds = []
    for index, entry in enumerate(entries):
        if isinstance(entry, (int, float)) and not isinstance(entry, bool):
            bounds.append(value_range(entry, f"{label} for tag {index + 1}", 0.0, ERROR_LIMIT))
            continue
        node = mapping(entry, f"{label} entry")
        x = value_range(node.get("x", default), f"{label} x", 0.0, ERROR_LIMIT)
        y = value_range(node.get("y", default), f"{label} y", 0.0, ERROR_LIMIT)
        bounds.append(max(x, y))
    return bounds


def _frame_size(payload):
    node = mapping(payload, "Camera native frame")
    width = int(value_range(node.get("width"), "Camera frame width (px)", 8, 2048))
    height = int(value_range(node.get("height"), "Camera frame height (px)", 8, 2048))
    return width, height


def _neighbourhood(payload):
    return value_range(payload.get("neighbourhood_px", NEIGHBOURHOOD_DEFAULT),
                       "Readable tag neighbourhood radius (px)", 0.0, NEIGHBOURHOOD_LIMIT)


def _tolerance(payload):
    return value_range(payload.get("scale_length_tolerance", DEFAULT_SCALE_TOLERANCE),
                       "Allowed cross-scale length error", 0.0, 1.0)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _barycentric(point, triangle):
    """Barycentric coordinates of one point against a non-degenerate triangle."""
    a, b, c = triangle
    v0, v1, v2 = b - a, c - a, point - a
    determinant = v0[0] * v1[1] - v1[0] * v0[1]
    if abs(determinant) < 1e-9:
        return None
    v = (v2[0] * v1[1] - v1[0] * v2[1]) / determinant
    w = (v0[0] * v2[1] - v2[0] * v0[1]) / determinant
    return np.array([1.0 - v - w, v, w])


def _content_bounds(points, radius):
    """Axis-aligned bounds covering every point and its readable neighbourhood."""
    block = np.asarray(points, dtype=float)
    low = block.min(axis=0) - radius
    high = block.max(axis=0) + radius
    return low, high


def _frame_for_content(low, high, frame_w, frame_h, image_w, image_h):
    """Centred axis-aligned native frame over the content bounds.

    The frame lives in old-plate pixel coordinates and may extend beyond the
    old plate; that extension is reported as the out-of-image overhang.
    """
    width_span = float(high[0] - low[0])
    height_span = float(high[1] - low[1])
    x0 = (low[0] + high[0]) * 0.5 - frame_w * 0.5
    y0 = (low[1] + high[1]) * 0.5 - frame_h * 0.5
    rectangle = np.array([
        [x0, y0], [x0 + frame_w, y0], [x0 + frame_w, y0 + frame_h], [x0, y0 + frame_h]
    ])
    fits = width_span <= frame_w and height_span <= frame_h
    overhang_x = max(0.0, -x0, (x0 + frame_w) - image_w)
    overhang_y = max(0.0, -y0, (y0 + frame_h) - image_h)
    margin_x = max(0.0, frame_w - width_span) * 0.5
    margin_y = max(0.0, frame_h - height_span) * 0.5
    edge_margin = min(margin_x, margin_y)
    return {
        "rectangle": [[rounded(x, 3), rounded(y, 3)] for x, y in rectangle],
        "fits_native_frame": bool(fits),
        "minimum_edge_margin_px": rounded(edge_margin, 3),
        "minimum_edge_margin_fraction": rounded(edge_margin / min(frame_w, frame_h), 5),
        "out_of_plate_overhang_px": rounded(max(overhang_x, overhang_y), 3),
    }


def _gap_in_triangle(gap_polygon, triangle):
    coefficients = [_barycentric(point, triangle) for point in gap_polygon]
    if any(coeff is None for coeff in coefficients):
        return False, None
    stack = np.asarray(coefficients)
    return bool(np.all(stack >= -1e-7)), stack


def _barycentric_diff(ruler_end, triangle):
    """Difference of barycentric coordinate rows for the two ruler endpoints."""
    first = _barycentric(ruler_end[0], triangle)
    second = _barycentric(ruler_end[1], triangle)
    if first is None or second is None:
        raise InputError("The three selected tags are collinear and cannot anchor a frame.")
    return second - first


def _propagation_bound(diff, errors):
    """Worst-case per-axis error from L-infinity tag localisation bounds."""
    return float(np.sum(np.abs(diff) * np.asarray(errors, dtype=float)))


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def _plan_one(triple, tag_labels, gap_polygon, ruler, frame_w, frame_h,
              image_shape, radius, old_errors, new_errors, tolerance, mm_per_pixel):
    triangle = triple
    inside, _ = _gap_in_triangle(gap_polygon, triangle)
    reasons = []
    if not inside:
        reasons.append("gap-outside-triangle")
    area = 0.5 * abs(np.linalg.det(np.column_stack([triangle[1] - triangle[0], triangle[2] - triangle[0]])))
    if area < 1.0:
        reasons.append("degenerate-triangle")
    diff = _barycentric_diff(ruler, triangle) if not reasons else None
    gap_low, gap_high = _content_bounds(gap_polygon, 0.0)
    tag_low, tag_high = _content_bounds(triangle, radius)
    low = np.minimum(gap_low, tag_low)
    high = np.maximum(gap_high, tag_high)
    frame = _frame_for_content(low, high, frame_w, frame_h, image_shape[1], image_shape[0])
    if not frame["fits_native_frame"]:
        reasons.append("content-larger-than-native-frame")

    ruler_vector = ruler[1] - ruler[0]
    nominal_length_px = float(np.linalg.norm(ruler_vector))
    bound = None
    if diff is not None:
        geometry_bound = _propagation_bound(diff, old_errors) + _propagation_bound(diff, new_errors)
        scale_bound = nominal_length_px * tolerance
        total_px = geometry_bound + scale_bound
        bound = {
            "barycentric_difference": [rounded(value, 6) for value in diff],
            "geometry_localisation_bound_px": rounded(geometry_bound, 4),
            "scale_length_bound_px": rounded(scale_bound, 4),
            "position_difference_bound_px": rounded(total_px, 4),
            "position_difference_bound_mm": rounded(total_px * mm_per_pixel, 5),
            "axis_interval_px": [rounded(-total_px, 4), rounded(total_px, 4)],
            "guaranteed_relative_error": rounded(total_px / nominal_length_px, 6),
            "nominal_ruler_length_px": rounded(nominal_length_px, 3),
        }
    return {
        "tags": [{"label": label, "point": [rounded(v, 3) for v in point]}
                 for label, point in zip(tag_labels, triangle, strict=True)],
        "triangle": [[rounded(v, 3) for v in point] for point in triangle],
        "gap_inside_triangle": inside,
        "frame": frame,
        "error_budget": bound,
        "feasible": not reasons,
        "reasons": reasons,
    }


def plan_reshoot(frame, params):
    """Evaluate every tag triple and return the precision and margin choices."""
    shape = frame.shape
    gap_polygon = _point_list(params.get("gap_polygon"), shape, "Gap polygon", 3, 60)
    ruler = _point_list(params.get("ruler_points"), shape, "Cross-scale ruler endpoints", 2, 2)
    candidates, labels = _tag_candidates(params.get("tag_candidates"), shape)
    frame_w, frame_h = _frame_size(mapping(params.get("camera_native_frame"), "Camera native frame"))
    radius = _neighbourhood(params)
    tolerance = _tolerance(params)
    old_errors = _per_tag_errors(params.get("old_plate_localisation_px"), len(candidates),
                                 "Old plate localisation error", DEFAULT_OLD_ERROR)
    new_errors = _per_tag_errors(params.get("return_localisation_px"), len(candidates),
                                 "Return point localisation error", DEFAULT_NEW_ERROR)
    limit_fraction = value_range(params.get("maximum_relative_error", 0.08),
                                 "Maximum acceptable ruler relative error", 1e-5, 1.0)
    if len(candidates) < 3:
        raise InputError("Mark at least three placed locating tags.")

    evaluations = []
    for indices in combinations(range(len(candidates)), 3):
        triple = candidates[list(indices)]
        triple_labels = [labels[i] for i in indices]
        old_triple = [old_errors[i] for i in indices]
        new_triple = [new_errors[i] for i in indices]
        evaluations.append(_plan_one(
            triple, triple_labels, gap_polygon, ruler, frame_w, frame_h, shape, radius,
            old_triple, new_triple, tolerance, frame.metadata.mm_per_pixel,
        ))

    feasible = [item for item in evaluations if item["feasible"]]
    within_budget = [item for item in feasible
                     if item["error_budget"]["guaranteed_relative_error"] <= limit_fraction]
    pool = within_budget or feasible
    precision_choice = min(pool, key=lambda item: item["error_budget"]["guaranteed_relative_error"]) if pool else None
    margin_choice = max(pool, key=lambda item: item["frame"]["minimum_edge_margin_px"]) if pool else None

    def summary(choice, kind):
        if choice is None:
            return None
        result = dict(choice)
        result["choice"] = kind
        result["meets_error_limit"] = (
            choice["error_budget"]["guaranteed_relative_error"] <= limit_fraction
        )
        return result

    return {
        "title": "Came gap reshoot plan",
        "statistics": {
            "tag_candidates": len(candidates),
            "triples_evaluated": len(evaluations),
            "feasible_triples": len(feasible),
            "triples_within_error_limit": len(within_budget),
            "native_frame_px": [frame_w, frame_h],
            "neighbourhood_px": radius,
            "scale_length_tolerance": tolerance,
            "maximum_relative_error": limit_fraction,
        },
        "ruler_points": [[rounded(v, 3) for v in point] for point in ruler],
        "gap_polygon": [[rounded(v, 3) for v in point] for point in gap_polygon],
        "precision_choice": summary(precision_choice, "precision"),
        "margin_choice": summary(margin_choice, "margin"),
        "all_triples": evaluations,
        "legend": (
            "Guaranteed error is the worst-case propagated localisation bound plus the "
            "declared cross-scale length tolerance. It holds regardless of fit residuals."
        ),
    }


# ---------------------------------------------------------------------------
# Acceptance against a returned native frame
# ---------------------------------------------------------------------------

def _observed_tags(payload, shape):
    records = sequence(payload.get("observed_tags"), "Observed return tags", 1, 3)
    observed = {}
    for index, record in enumerate(records):
        node = mapping(record, "Observed return tag")
        index_value = int(value_range(node.get("tag_index", index), "Tag index", 0, 2))
        if index_value in observed:
            raise InputError(f"Tag {index_value + 1} is reported more than once.")
        if node.get("cropped") is True:
            observed[index_value] = None
            continue
        position = image_points([node.get("point")], shape, f"Return tag {index_value + 1} position", 1, 1)[0]
        observed[index_value] = position
    if set(observed) != {0, 1, 2}:
        raise InputError("Report all three return tags, marking a cropped tag explicitly.")
    return observed


def _neighbourhood_support(valid, point, radius):
    height, width = valid.shape
    x0 = max(0, int(np.ceil(point[0] - radius)))
    x1 = min(width, int(np.floor(point[0] + radius)) + 1)
    y0 = max(0, int(np.ceil(point[1] - radius)))
    y1 = min(height, int(np.floor(point[1] + radius)) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0.0, 0
    window = valid[y0:y1, x0:x1]
    total = window.size
    return float(window.sum()) / max(1, total), total


def _rectangle_contains_polygon(rectangle, polygon):
    low = rectangle.min(axis=0)
    high = rectangle.max(axis=0)
    return bool(np.all(polygon >= low - 1e-6) and np.all(polygon <= high + 1e-6))


def evaluate_return(store, job, return_handle, payload):
    """Re-check a returned native frame against the issued three-tag plan."""
    plan = mapping(job["plan"], "Stored reshoot plan")
    selection = mapping(plan.get("selection"), "Issued tag selection")
    triangle_old = np.asarray(selection.get("triangle"), dtype=float)
    radius = float(plan.get("neighbourhood_px", NEIGHBOURHOOD_DEFAULT))
    frame = store.load_frame(return_handle)
    declared_w, declared_h = (int(v) for v in plan.get("native_frame_px"))
    native_match = frame.shape == (declared_h, declared_w)

    observed = _observed_tags(payload, frame.shape)
    tag_rows = []
    located_old, located_new = [], []
    for index, old_point in enumerate(triangle_old):
        new_point = observed.get(index)
        row = {
            "tag_index": index,
            "label": selection["tags"][index]["label"],
            "old_plate_point": [rounded(v, 3) for v in old_point],
            "return_point": None if new_point is None else [rounded(v, 3) for v in new_point],
            "cropped": new_point is None,
            "neighbourhood_support_fraction": None,
            "neighbourhood_readable": False,
        }
        if new_point is not None:
            support_fraction, _ = _neighbourhood_support(frame.valid, new_point, radius)
            row["neighbourhood_support_fraction"] = rounded(support_fraction, 4)
            row["neighbourhood_readable"] = support_fraction >= MIN_FRACTION_MARGIN
            located_old.append(old_point)
            located_new.append(new_point)
        tag_rows.append(row)

    reasons = []
    matrix = None
    residuals = None
    frame_rectangle = None
    budget = plan.get("error_budget")
    if len(located_new) < 3:
        reasons.append("locating-tag-cropped")
    else:
        try:
            matrix, _ = fit_transform(np.asarray(located_old), np.asarray(located_new), "affine")
        except InputError:
            reasons.append("degenerate-tag-geometry")
            matrix = None
        if matrix is not None:
            mapped = apply_transform(np.asarray(located_new), matrix)
            residuals = [rounded(float(np.linalg.norm(mapped[i] - located_old[i])), 4) for i in range(3)]
            height, width = frame.shape
            corners = np.array([[-0.5, -0.5], [width - 0.5, -0.5],
                                [width - 0.5, height - 0.5], [-0.5, height - 0.5]])
            frame_rectangle = apply_transform(corners, matrix)
            gap_polygon = np.asarray(plan.get("gap_polygon"), dtype=float)
            if not _rectangle_contains_polygon(frame_rectangle, gap_polygon):
                reasons.append("gap-not-fully-covered")
        if any(not row["neighbourhood_readable"] for row in tag_rows):
            reasons.append("tag-neighbourhood-unreadable")

    if not native_match:
        reasons.append("native-frame-size-mismatch")
    if matrix is not None:
        limit = float(plan.get("maximum_relative_error", 0.08))
        if budget["guaranteed_relative_error"] > limit:
            reasons.append("declared-error-limit-exceeded")

    status = STATUS_ACCEPTED if not reasons else STATUS_PENDING
    return {
        "status": status,
        "reasons": reasons,
        "native_frame_match": native_match,
        "return_frame_px": [frame.shape[1], frame.shape[0]],
        "declared_frame_px": [declared_w, declared_h],
        "fit_residuals_px": residuals,
        "fit_note": "Three tags define an exact affine fit; residuals do not reduce the propagated bound.",
        "return_frame_in_old_plate": None if frame_rectangle is None else
        [[rounded(v, 3) for v in point] for point in frame_rectangle],
        "tags": tag_rows,
        "guaranteed_error_budget": budget,
        "old_plate_pixel_ranges": plan.get("pixel_ranges"),
        "return_pixel_ranges": {
            "frame": [0, 0, frame.shape[1] - 1, frame.shape[0] - 1],
            "measured_pixels": int(frame.valid.sum()),
        },
    }


def plan_pixel_ranges(plan):
    """Pixel windows cited in the issued plan, in old-plate coordinates."""
    gap = np.asarray(plan["gap_polygon"], dtype=float)
    rectangle = np.asarray(plan["selection"]["frame"]["rectangle"], dtype=float)
    return {
        "gap_window": [int(np.floor(gap[:, 0].min())), int(np.floor(gap[:, 1].min())),
                       int(np.ceil(gap[:, 0].max())), int(np.ceil(gap[:, 1].max()))],
        "native_frame_window": [int(np.floor(rectangle[:, 0].min())), int(np.floor(rectangle[:, 1].min())),
                                int(np.ceil(rectangle[:, 0].max())), int(np.ceil(rectangle[:, 1].max()))],
    }


def _polyline(draw, points, fill, width=2):
    draw.line([(float(x), float(y)) for x, y in points], fill=fill, width=width, joint="curve")


def annotate_plan(rgb, plan):
    """Draw gap, ruler, tag triangle and the proposed native frame on the old plate."""
    from PIL import Image, ImageDraw

    image = Image.fromarray(np.asarray(rgb, dtype=np.uint8)).convert("RGB")
    draw = ImageDraw.Draw(image)
    gap = [tuple(point) for point in plan["gap_polygon"]]
    draw.polygon(gap, outline=(246, 114, 113), fill=(246, 114, 113, 60))
    ruler = [tuple(point) for point in plan["ruler_points"]]
    _polyline(draw, ruler, (154, 245, 151), 3)
    for point in ruler:
        draw.ellipse((point[0] - 4, point[1] - 4, point[0] + 4, point[1] + 4),
                     outline=(154, 245, 151), width=2)
    selection = plan["selection"]
    triangle = [tuple(point) for point in selection["triangle"]]
    _polyline(draw, triangle + [triangle[0]], (250, 200, 111), 2)
    for index, tag in enumerate(selection["tags"]):
        x, y = tag["point"]
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(250, 200, 111), outline=(20, 28, 34))
        draw.text((x + 7, y - 7), str(index + 1), fill=(250, 200, 111))
    frame_rect = [tuple(point) for point in selection["frame"]["rectangle"]]
    _polyline(draw, frame_rect + [frame_rect[0]], (103, 196, 238), 3)
    return np.asarray(image)


def annotate_acceptance(rgb, acceptance):
    """Draw observed tags and the returned frame mapped back onto the old grid."""
    from PIL import Image, ImageDraw

    image = Image.fromarray(np.asarray(rgb, dtype=np.uint8)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for tag in acceptance["tags"]:
        point = tag["return_point"]
        if point is None:
            continue
        colour = (154, 245, 151) if tag["neighbourhood_readable"] else (246, 114, 113)
        x, y = point
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=colour, outline=(20, 28, 34))
        draw.text((x + 7, y - 7), str(tag["tag_index"] + 1), fill=colour)
    rectangle = acceptance.get("return_frame_in_old_plate")
    if rectangle:
        points = [tuple(point) for point in rectangle]
        _polyline(draw, points + [points[0]], (103, 196, 238), 3)
    return np.asarray(image)
