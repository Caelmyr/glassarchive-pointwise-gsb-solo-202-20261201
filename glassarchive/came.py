"""Widths, breaks and face profiles from photographed lead sections."""

from dataclasses import dataclass

import numpy as np

from .colour import luminance_from_frame
from .panel import Window, came_pixels
from .spatial import image_points, sample
from .values import InputError, rounded, value_range


@dataclass(frozen=True)
class Transect:
    xy: np.ndarray
    distances: np.ndarray
    samples: np.ndarray
    widths: np.ndarray
    pitch: float


def _station_coords(frame, options):
    points = image_points(options.get("points"), frame.shape, "Lead centre line", 2, 2)
    dx, dy = points[1] - points[0]
    length = np.hypot(dx, dy)
    if length < 3:
        raise InputError("Mark a line at least three original pixels long.")
    pitch = frame.metadata.mm_per_pixel
    requested = value_range(options.get("spacing_mm", 1.8), "Station spacing in millimetres", .01, 100)
    count = max(2, int(np.ceil(length * pitch / requested)) + 1)
    if count > 850:
        raise InputError("Use a shorter line or wider station spacing.")
    half = value_range(options.get("half_width_mm", 5), "Half-width in millimetres", .10, 45)
    offsets = np.linspace(-half / pitch, half / pitch, min(101, max(9, int(np.ceil(half / pitch)) * 2 + 1)))
    along = np.linspace(0, 1, count)
    xy = points[0] + along[:, None] * (points[1] - points[0])
    normal = np.array([-dy, dx]) / length
    samples = xy[:, None, :] + offsets[None, :, None] * normal
    return points, Transect(xy, along * length * pitch, samples, offsets * pitch, pitch)


def _central_width(seen, dark, offsets):
    middle = len(dark) // 2
    if not seen[middle]:
        return None, "unmeasured centre", None, None
    if not dark[middle]:
        return None, "centre outside visible lead", None, None
    front = middle
    back = middle
    while front > 0 and seen[front - 1] and dark[front - 1]:
        front -= 1
    while back < len(dark) - 1 and seen[back + 1] and dark[back + 1]:
        back += 1
    if front == 0 or back == len(dark) - 1:
        return None, "lead boundary beyond sampled width", front, back
    if not (seen[front - 1] and seen[back + 1]):
        return None, "unmeasured lead flank", front, back
    left = (offsets[front - 1] + offsets[front]) / 2
    right = (offsets[back] + offsets[back + 1]) / 2
    return float(right - left), "two measured flanks", front, back


def _paint_points(mask, samples):
    if not len(samples):
        return
    points = np.rint(samples).astype(int)
    xs, ys = points[:, 0], points[:, 1]
    checked = (xs >= 0) & (xs < mask.shape[1]) & (ys >= 0) & (ys < mask.shape[0])
    mask[ys[checked], xs[checked]] = True


def lead_transect(frame, options):
    points, line = _station_coords(frame, options)
    light, valid = luminance_from_frame(frame)
    whole = Window(points, np.ones(frame.shape, dtype=bool), valid, light, line.pitch)
    lead = came_pixels(frame, whole, options)
    strength, support = sample(lead.astype(float), valid, line.samples)
    observed = np.isfinite(strength) & (support >= .98)
    dark = observed & (strength >= .55)
    successful = np.zeros_like(valid)
    pending = np.zeros_like(valid)
    rows = []
    widths = []
    for number, (xy, distance, sample_xy, keep, material) in enumerate(
        zip(line.xy, line.distances, line.samples, observed, dark, strict=True), 1
    ):
        width, state, left, right = _central_width(keep, material, line.widths)
        if width is None:
            _paint_points(pending, np.asarray([xy]))
        else:
            widths.append(width)
            _paint_points(successful, sample_xy[left:right + 1])
        rows.append({
            "station": number, "distance_mm": rounded(distance, 4),
            "centre_x": rounded(xy[0], 4), "centre_y": rounded(xy[1], 4),
            "width_mm": rounded(width, 4) if width is not None else None, "reason": state,
            "measured_cross_samples": int(keep.sum()),
        })
    stats = {
        "requested_stations": len(rows), "complete_stations": len(widths),
        "withheld_stations": len(rows) - len(widths),
        "median_width_mm": rounded(np.median(widths), 4) if widths else None,
        "maximum_width_mm": rounded(max(widths), 4) if widths else None,
        "run_length_mm": rounded(line.distances[-1], 4),
    }
    return {
        "title": "Lead came section widths", "annotation": points.tolist(),
        "statistics": stats, "stations": rows,
        "legend": "Width runs through the continuous dark centre and stops only at two observed non-lead flanks. An unmeasured flank leaves the width empty.",
    }, {
        "main": np.where(valid, light, np.nan), "support": valid,
        "lead": successful, "uncertain": pending,
    }
