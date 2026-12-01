"""Registered condition and colour evidence from documented treatment stages."""

import numpy as np
from scipy.ndimage import binary_dilation

from .colour import luminance_from_frame, rgb_lab
from .panel import ORTHOGONAL, component_box, component_center, labelled_regions, came_pixels, read_window
from .registration import fit_registration
from .spatial import warp
from .values import InputError, integer, rounded, value_range


def check_stages(first, second):
    if (first.metadata.stage, second.metadata.stage) != ("before", "after"):
        raise InputError("Select the recorded before photograph first and the recorded after photograph second.")
    illumination = first.metadata.light_mode
    if illumination == "unrecorded" or second.metadata.light_mode != illumination:
        raise InputError("Use two photographed stages under the same documented illumination.")


def _registered_channels(first, second, options):
    matrix, fit = fit_registration(first, second, options)
    channels = np.moveaxis(rgb_lab(second.rgb), -1, 0)
    projected = [warp(channel, second.valid, matrix, first.shape) for channel in channels]
    target = np.stack([entry[0] for entry in projected], axis=-1)
    support = (projected[0][1] >= .98) & np.isfinite(target).all(axis=2)
    return target, support, matrix, fit


def repair_comparison(first, second, options):
    check_stages(first, second)
    window = read_window(first, options)
    registered, second_seen, matrix, fit = _registered_channels(first, second, options)
    common = window.seen & second_seen
    if np.count_nonzero(common) < 32:
        raise InputError("The treatment comparison needs at least 32 jointly observed pixels.")
    reference = rgb_lab(first.rgb)
    delta = registered - reference
    magnitude = np.linalg.norm(delta, axis=-1)
    limit = value_range(options.get("change_delta", 8), "Minimum visible colour difference", .5, 80)
    minimum = integer(options.get("minimum_pixels", 18), "Minimum changed patch pixels", 3, 20000)
    changed = common & (magnitude >= limit)
    candidates, boxes, omitted = labelled_regions(changed, minimum, 80)
    numbers = np.zeros_like(candidates)
    rows = []
    unsupported = window.domain & ~common
    uncertain_edge = binary_dilation(unsupported, structure=ORTHOGONAL)
    for row_index, (key, slices, size) in enumerate(boxes, 1):
        area = candidates[slices] == key
        numbers[slices][area] = row_index
        local_delta = delta[slices][area]
        rows.append({
            "patch": row_index, "pixels": size, "area_mm2": rounded(size * window.pitch**2, 5),
            "bounds_xyxy": component_box(slices), "centre_xy": component_center(area, slices),
            "median_lightness_delta": rounded(np.median(local_delta[:, 0]), 4),
            "median_green_red_delta": rounded(np.median(local_delta[:, 1]), 4),
            "median_blue_yellow_delta": rounded(np.median(local_delta[:, 2]), 4),
            "touches_missing_support": bool(np.any(area & uncertain_edge[slices])),
        })
    named = numbers > 0
    return {
        "title": "Before / after repair comparison", "annotation": window.outline.tolist(),
        "statistics": {
            "common_pixels": int(common.sum()), "measured_area_mm2": window.area(common),
            "changed_pixels": int(named.sum()), "changed_area_mm2": window.area(named),
            "unmeasured_pixels": int(unsupported.sum()), "visible_patches": len(rows),
            "additional_patches": omitted, "median_delta_lab": rounded(np.median(magnitude[common]), 4),
        },
        "change_patches": rows, "registration": fit, "matrix": matrix.tolist(),
        "legend": "Only common measured pixels contribute to the Lab difference. A change reports image appearance.",
    }, {
        "main": np.where(common, magnitude, np.nan), "support": common, "gaps": unsupported,
        "unusual": named, "warm": named & (delta[..., 0] > 0),
        "cold": named & (delta[..., 0] < 0), "category": numbers,
    }


def paint_ledger(frame, options):
    if frame.metadata.light_mode not in ("reflected", "raking"):
        raise InputError("Choose reflected or raking light to examine the surface paint cue.")
    window = read_window(frame, options)
    luminance, _ = luminance_from_frame(frame)
    lab = rgb_lab(frame.rgb)
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    low = value_range(options.get("paint_luma", .18), "Maximum painted cue luminance", .025, .65)
    contrast = value_range(options.get("paint_chroma", 12), "Minimum painted cue chroma", 1, 80)
    minimum = integer(options.get("minimum_pixels", 12), "Minimum paint cluster size", 2, 3000)
    came = came_pixels(frame, window, options)
    pigment = window.seen & (luminance <= low) & (chroma >= contrast) & ~came
    near_lead = binary_dilation(came, structure=ORTHOGONAL, iterations=2)
    near_missing = binary_dilation(window.missing, structure=ORTHOGONAL)
    labels, boxes, omitted = labelled_regions(pigment, minimum, 80)
    rows = []
    kept = np.zeros_like(pigment)
    for row_index, (key, slices, size) in enumerate(boxes, 1):
        patch = labels[slices] == key
        kept[slices] |= patch
        rows.append({
            "paint_trace": row_index, "pixels": size, "area_mm2": rounded(size * window.pitch**2, 5),
            "bounds_xyxy": component_box(slices), "centre_xy": component_center(patch, slices),
            "median_chroma": rounded(np.median(chroma[slices][patch]), 3),
            "near_visible_lead": bool(np.any(patch & near_lead[slices])),
            "touches_missing_support": bool(np.any(patch & near_missing[slices])),
        })
    return {
        "title": "Painted detail ledger", "annotation": window.outline.tolist(),
        "statistics": window.coverage() | {"paint_cue_pixels": int(kept.sum()), "paint_cue_area_mm2": window.area(kept),
                                           "listed_areas": len(rows), "more_areas": omitted},
        "paint_traces": rows,
        "legend": "Dark chromatic details are recorded on measured reflected light. Lead and missing support have their own overlays.",
    }, {
        "main": np.where(window.seen, chroma, np.nan), "support": window.seen,
        "paint": kept, "lead": came, "gaps": window.missing,
    }
