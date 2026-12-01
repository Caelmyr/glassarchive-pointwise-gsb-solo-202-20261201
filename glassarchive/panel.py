"""Panel fragments and support on the measured pixel grid."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import binary_dilation, binary_erosion, find_objects, label

from .colour import luminance_from_frame, rgb_lab
from .registration import fit_registration
from .spatial import read_polygon, warp
from .values import InputError, integer, rounded, value_range


ORTHOGONAL = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=bool)


@dataclass(frozen=True)
class Window:
    outline: np.ndarray
    domain: np.ndarray
    seen: np.ndarray
    light: np.ndarray
    pitch: float

    @property
    def missing(self):
        return self.domain & ~self.seen

    def area(self, pixels):
        return rounded(int(np.count_nonzero(pixels)) * self.pitch**2, 5)

    def coverage(self):
        count = int(self.domain.sum())
        seen = int(self.seen.sum())
        return {
            "window_pixels": count,
            "measured_pixels": seen,
            "unmeasured_pixels": count - seen,
            "observed_area_mm2": self.area(self.seen),
            "unmeasured_area_mm2": self.area(self.missing),
        }


def read_window(frame, options):
    outline, domain = read_polygon(options.get("points"), frame.shape)
    brightness, valid = luminance_from_frame(frame)
    seen = domain & valid
    if not np.any(seen):
        raise InputError("The marked area contains no measured pixels.")
    return Window(outline, domain, seen, brightness, frame.metadata.mm_per_pixel)


def came_pixels(frame, window, options):
    limit = value_range(options.get("dark_limit", .12), "Maximum lead luminance", .015, .5)
    color_limit = value_range(options.get("colour_span", .17), "Maximum lead RGB span", .01, .6)
    chroma = np.ptp(frame.rgb, axis=-1).astype(np.float32) / 255
    return window.seen & (window.light <= limit) & (chroma <= color_limit)


def labelled_regions(mask, minimum, limit):
    labels, count = label(mask, structure=ORTHOGONAL)
    sizes = np.bincount(labels.ravel())
    eligible = [key for key in range(1, count + 1) if sizes[key] >= minimum]
    eligible.sort(key=lambda key: (-int(sizes[key]), key))
    order = sorted(eligible[:limit])
    objects = find_objects(labels) if order else []
    return labels, [(key, objects[key - 1], int(sizes[key])) for key in order], max(0, len(eligible) - limit)


def component_center(piece, slices):
    ys, xs = np.nonzero(piece)
    return [rounded(xs.mean() + slices[1].start, 3), rounded(ys.mean() + slices[0].start, 3)]


def component_box(slices):
    rows, cols = slices
    return [cols.start, rows.start, cols.stop, rows.stop]


def rim_contact(mask):
    rim = np.zeros(mask.shape, dtype=bool)
    rim[[0, -1], :] = True
    rim[:, [0, -1]] = True
    return rim


def lead_distribution(frame, options):
    window = read_window(frame, options)
    came = came_pixels(frame, window, options)
    minimum = integer(options.get("minimum_pixels", 12), "Minimum connected lead pixels", 1, 10000)
    candidates, boxes, omitted = labelled_regions(came, minimum, 80)
    grouped = np.zeros_like(candidates)
    rows = []
    edge = rim_contact(window.domain) | (window.domain & ~binary_erosion(window.domain, structure=ORTHOGONAL))
    unknown_edge = binary_dilation(window.missing, structure=ORTHOGONAL)
    for index, (key, slices, count) in enumerate(boxes, 1):
        piece = candidates[slices] == key
        grouped[slices][piece] = index
        rows.append({
            "lead_region": index, "original_pixels": count, "area_mm2": rounded(count * window.pitch**2, 5),
            "bounds_xyxy": component_box(slices), "centre_xy": component_center(piece, slices),
            "touches_window_edge": bool(np.any(piece & edge[slices])),
            "touches_unobserved": bool(np.any(piece & unknown_edge[slices])),
        })
    statistics = window.coverage() | {
        "lead_cue_pixels": int(came.sum()), "lead_cue_area_mm2": window.area(came),
        "listed_regions": len(rows), "further_regions": omitted,
    }
    report = {
        "title": "Lead came distribution", "annotation": window.outline.tolist(),
        "statistics": statistics, "lead_regions": rows,
        "legend": "Dark, near-neutral pixels indicate visible lead. A touching gap can interrupt a region.",
    }
    return report, {
        "main": np.where(window.seen, window.light, np.nan), "support": window.seen,
        "lead": came, "gaps": window.missing, "category": grouped,
    }


def pane_inventory(frame, options):
    window = read_window(frame, options)
    came = came_pixels(frame, window, options)
    pane_minimum = integer(options.get("minimum_pixels", 220), "Minimum pane fragment pixels", 8, 100000)
    candidates, boxes, omitted = labelled_regions(window.seen & ~came, pane_minimum, 100)
    grouped = np.zeros_like(candidates)
    colors = rgb_lab(frame.rgb)
    boundary = window.domain & ~binary_erosion(window.domain, structure=ORTHOGONAL)
    unknown_edge = binary_dilation(window.missing, structure=ORTHOGONAL)
    lead_edge = binary_dilation(came, structure=ORTHOGONAL)
    provisional = np.zeros_like(window.seen)
    rows = []
    for index, (key, slices, count) in enumerate(boxes, 1):
        piece = candidates[slices] == key
        grouped[slices][piece] = index
        clipped = bool(np.any(piece & boundary[slices]))
        unknown = bool(np.any(piece & unknown_edge[slices]))
        if clipped or unknown:
            provisional[slices] |= piece
        pane_edge = piece & ~binary_erosion(piece, structure=ORTHOGONAL)
        measured_lead = piece & lead_edge[slices]
        area_mm = count * window.pitch**2
        rows.append({
            "piece": f"P{index:02}", "original_pixels": count, "area_mm2": rounded(area_mm, 5),
            "bounds_xyxy": component_box(slices), "centre_xy": component_center(piece, slices),
            "visible_rim_pixels": int(pane_edge.sum()), "rim_touches_lead_pixels": int(measured_lead.sum()),
            "median_lab": [rounded(value, 2) for value in np.median(colors[slices][piece], axis=0)],
            "touches_window_edge": clipped, "touches_unobserved": unknown,
            "status": "partial evidence" if clipped or unknown else "contained",
        })
    statistics = window.coverage() | {
        "visible_fragments": len(rows), "additional_fragments": omitted,
        "contained_fragments": sum(row["status"] == "contained" for row in rows),
        "partial_fragments": sum(row["status"] == "partial evidence" for row in rows),
    }
    return {
        "title": "Glass fragment register", "annotation": window.outline.tolist(),
        "statistics": statistics, "fragments": rows,
        "legend": "Visible components use four-way contact. A window edge or missing exposure leaves the fragment provisional.",
    }, {
        "main": np.where(window.seen, window.light, np.nan), "support": window.seen,
        "pane": grouped > 0, "lead": came, "uncertain": provisional, "gaps": window.missing,
        "category": grouped,
    }


def _paired_luminance(first, second, options):
    window = read_window(first, options)
    matrix, fit = fit_registration(first, second, options)
    other_light, other_valid = luminance_from_frame(second)
    aligned, weights = warp(other_light, other_valid, matrix, first.shape)
    other_seen = window.domain & np.isfinite(aligned) & (weights >= .98)
    return window, aligned, other_seen, matrix, fit


def paired_coverage(first, second, options):
    window, aligned, other_seen, matrix, fit = _paired_luminance(first, second, options)
    both = window.seen & other_seen
    first_only = window.seen & ~other_seen
    second_only = other_seen & ~window.seen
    neither = window.domain & ~(window.seen | other_seen)
    classes = [
        ("Both photographs", both), ("Reference only", first_only),
        ("Second only", second_only), ("Unobserved in both", neither),
    ]
    rows = [
        {"availability": name, "pixels": int(mask.sum()), "area_mm2": window.area(mask)}
        for name, mask in classes
    ]
    report = {
        "title": "Paired panel coverage", "annotation": window.outline.tolist(), "transform": matrix.tolist(),
        "statistics": {"common_pixels": int(both.sum()), "common_area_mm2": window.area(both),
                       "one_photo_pixels": int((first_only | second_only).sum()), "neither_pixels": int(neither.sum())},
        "coverage": rows, "registration": fit,
        "legend": "Geometric overlap and measured support are different. The grid is the first photograph.",
    }
    return report, {
        "main": np.where(window.seen | other_seen, np.where(window.seen, window.light, aligned), np.nan),
        "support": window.seen | other_seen, "selection": both, "gaps": neither,
        "first_only": first_only, "second_only": second_only,
    }


def combined_observation(first, second, options):
    window, aligned, other_seen, matrix, fit = _paired_luminance(first, second, options)
    if first.metadata.light_mode != "transmitted" or second.metadata.light_mode not in ("reflected", "raking"):
        raise InputError("Use transmitted light first and reflected or raking light second for this observation.")
    both = window.seen & other_seen
    bright = value_range(options.get("backlight_min", .77), "Transmitted opening cue", .1, .99)
    dark = value_range(options.get("reflection_max", .18), "Reflected opening cue", .01, .7)
    first_cue = window.seen & (window.light >= bright)
    second_cue = other_seen & (aligned <= dark)
    candidate = both & first_cue & second_cue
    conflicting = both & (first_cue ^ second_cue)
    minimum = integer(options.get("minimum_pixels", 9), "Minimum jointly observed site pixels", 1, 1000)
    labels, boxes, omitted = labelled_regions(candidate, minimum, 60)
    numbered = np.zeros_like(labels)
    rows = []
    for index, (key, slices, count) in enumerate(boxes, 1):
        piece = labels[slices] == key
        numbered[slices][piece] = index
        rows.append({
            "site": index, "original_pixels": count, "area_mm2": rounded(count * window.pitch**2, 5),
            "bounds_xyxy": component_box(slices), "centre_xy": component_center(piece, slices),
        })
    qualified = numbered > 0
    unobserved = window.domain & ~both
    return {
        "title": "Two-light glass loss evidence", "annotation": window.outline.tolist(), "transform": matrix.tolist(),
        "statistics": {"co_visible_pixels": int(both.sum()), "opening_cue_pixels": int(qualified.sum()),
                       "opening_cue_area_mm2": window.area(qualified), "conflicting_pixels": int(conflicting.sum()),
                       "unresolved_pixels": int(unobserved.sum()), "listed_sites": len(rows), "more_sites": omitted},
        "loss_sites": rows, "registration": fit,
        "legend": "An opening cue needs a bright transmitted observation and a dark reflected observation. A cue is shared photographic evidence, not a material identification.",
    }, {
        "main": np.where(both, window.light - aligned, np.nan), "support": both,
        "loss": qualified, "uncertain": conflicting, "gaps": unobserved, "category": numbered,
    }
