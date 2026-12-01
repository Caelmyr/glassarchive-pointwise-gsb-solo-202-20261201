"""Helpers for building two registered synthetic reflection captures."""

import numpy as np
from PIL import Image, ImageDraw

from glassarchive.frame import Frame, Scene


def make_pair(shift=18, height=160, width=220, seed=7):
    rng = np.random.default_rng(seed)
    base = np.zeros((height, width, 3), dtype=np.uint8)
    base[:] = (90, 110, 130)
    image = Image.fromarray(base)
    draw = ImageDraw.Draw(image)
    draw.ellipse((118, 60, 152, 104), fill=(40, 26, 18))
    draw.line((122, 70, 148, 96), fill=(30, 20, 14), width=2)
    first = np.clip(
        np.asarray(image).astype(np.int16) + rng.integers(-4, 5, (height, width, 3), dtype=np.int16),
        0, 255,
    ).astype(np.uint8)
    second = np.roll(first, -shift, axis=1)
    second = np.clip(second.astype(np.int16) + rng.integers(-6, 7, second.shape), 0, 255).astype(np.uint8)
    valid0 = np.ones((height, width), dtype=bool)
    valid1 = np.ones((height, width), dtype=bool)
    valid0[40:80, 170:190] = False
    valid1[30:70, 20:40] = False
    valid0[120:132, 96:108] = False
    valid1[120:132, 96:108] = False
    meta0 = Scene.read({"name": "A", "light_mode": "reflected", "stage": "after", "mm_per_pixel": 0.2})
    meta1 = Scene.read({"name": "B", "light_mode": "reflected", "stage": "after", "mm_per_pixel": 0.2})
    return Frame(first, valid0, meta0), Frame(second, valid1, meta1)


def default_params(**overrides):
    params = {
        "model": "translation", "shift_x": 18, "shift_y": 0, "candidate": "smooth",
        "band_polygon": [[60, 10], [180, 10], [180, 150], [60, 150]],
        "cluster_polygons": [[[118, 60], [152, 60], [152, 104], [118, 104]]],
        "cluster_source": "first", "brush_strokes": [[[122, 70], [148, 96]]],
    }
    params.update(overrides)
    return params
