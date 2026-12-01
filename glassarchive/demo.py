"""Reproducible synthetic study panel under two lights before and after treatment."""

from dataclasses import dataclass
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter

from .frame import Frame, Scene


TRAINING_SOURCE = "glassarchive-north-aisle-v1"
TRAINING_LABEL = "North aisle study · GA-01"
WIDTH, HEIGHT = 720, 504
PANEL = [(75, 453), (75, 196), (96, 135), (155, 82), (256, 44), (360, 29),
         (464, 44), (565, 82), (624, 135), (645, 196), (645, 453)]
JOINTS = (
    [(360, 29), (360, 453)], [(75, 251), (645, 251)],
    [(75, 196), (183, 174), (275, 111), (360, 77), (445, 111), (537, 174), (645, 196)],
    [(196, 251), (196, 453)], [(524, 251), (524, 453)],
    [(196, 411), (276, 351), (360, 326), (444, 351), (524, 411)],
    [(258, 251), (258, 327), (196, 366)], [(462, 251), (462, 327), (524, 366)],
)
PALETTE = (
    (72, 136, 151), (79, 123, 174), (194, 139, 70), (120, 154, 100),
    (156, 80, 68), (126, 116, 163), (101, 155, 176), (204, 169, 90),
    (149, 172, 114), (95, 144, 167), (185, 114, 80), (136, 95, 111),
)


@dataclass(frozen=True)
class Exposure:
    name: str
    mode: str
    stage: str
    at: str
    seed: int
    offset: tuple[int, int]
    holes: tuple[tuple[int, int, int, int], ...]


EXPOSURES = (
    Exposure("Before · transmitted", "transmitted", "before", "2026-10-21T09:15:00Z", 91, (0, 0),
             ((524, 262, 544, 281), (145, 181, 153, 214))),
    Exposure("Before · reflected", "reflected", "before", "2026-10-21T09:27:00Z", 203, (0, 0),
             ((352, 289, 366, 312), (265, 443, 283, 451))),
    Exposure("After · transmitted", "transmitted", "after", "2026-10-29T15:01:00Z", 503, (3, -2),
             ((521, 268, 542, 278),)),
    Exposure("After · reflected", "reflected", "after", "2026-10-29T15:13:00Z", 421, (3, -2),
             ((171, 351, 182, 381), (600, 220, 615, 235))),
    Exposure("After · reflected · overlap", "reflected", "after", "2026-10-29T15:26:00Z", 613, (16, 4),
             ((300, 360, 322, 388), (70, 120, 96, 146))),
)


def _mask(draw):
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    draw(ImageDraw.Draw(image))
    return np.asarray(image) > 0


def _panel(draw):
    draw.polygon(PANEL, fill=255)


def _lead(draw):
    draw.line([*PANEL, PANEL[0]], fill=255, width=13, joint="curve")
    for index, line in enumerate(JOINTS):
        draw.line(line, fill=255, width=9 if index < 3 else 7, joint="curve")
    draw.ellipse((311, 149, 409, 247), outline=255, width=8)


def _paint(draw):
    for x, y, turn in ((113, 276, 41), (407, 292, 145), (557, 310, 53), (274, 179, 187)):
        draw.arc((x, y, x + 88, y + 93), turn, turn + 193, fill=255, width=4)
        draw.arc((x + 12, y + 14, x + 71, y + 76), turn + 8, turn + 170, fill=255, width=3)
        for i in range(3):
            px = x + 13 + 17 * i
            py = y + 69 - 6 * i
            draw.polygon([(px, py), (px + 8, py - 11), (px + 17, py - 4), (px + 8, py + 4)], fill=255)


def _opening(draw):
    draw.polygon([(220, 327), (242, 330), (249, 343), (235, 359), (214, 351), (215, 336)], fill=255)


def _hairline(draw):
    draw.line([(415, 105), (426, 124), (430, 147), (450, 174), (457, 201)], fill=255, width=2)


def _panes(panel, came):
    from scipy.ndimage import label

    panes, count = label(panel & ~came)
    base = np.empty((HEIGHT, WIDTH, 3), dtype=np.float32)
    base[:] = (48, 55, 62)
    for index in range(1, count + 1):
        base[panes == index] = PALETTE[(index - 1) % len(PALETTE)]
    return base


def _scene():
    glass = _mask(_panel)
    lead = _mask(_lead)
    paint = _mask(_paint)
    opening = _mask(_opening)
    crack = _mask(_hairline)
    return glass, lead, paint, opening, crack, _panes(glass, lead)


def _move(image, offset, background):
    dx, dy = offset
    if (dx, dy) == (0, 0):
        return image
    result = np.broadcast_to(np.asarray(background, dtype=image.dtype), image.shape).copy()
    ys = slice(max(0, -dy), min(HEIGHT, HEIGHT - dy))
    xs = slice(max(0, -dx), min(WIDTH, WIDTH - dx))
    into_y = slice(max(0, dy), min(HEIGHT, HEIGHT + dy))
    into_x = slice(max(0, dx), min(WIDTH, WIDTH + dx))
    result[into_y, into_x] = image[ys, xs]
    return result


def _render(exposure, samples):
    glass, lead, paint, opening, crack, base = samples
    rng = np.random.default_rng(exposure.seed)
    yy, xx = np.indices((HEIGHT, WIDTH))
    grain = gaussian_filter(rng.normal(0, 1, glass.shape).astype(np.float32), 1.2) * 13
    flow = 2.4 * np.sin((yy + xx * .18) / 4.5) + 5 * np.sin(xx / 36 + yy / 93)
    soft = 1 + .12 * (xx / WIDTH - .5) - .11 * (yy / HEIGHT - .5)
    if exposure.mode == "transmitted":
        surface = base * soft[..., None] * 1.18 + 13
        lead_colour, paint_colour = (38, 40, 44), (80, 36, 19)
        broken_colour = (251, 249, 238)
        outside = (48, 55, 62)
    else:
        surface = base * soft[..., None] * .75 + 26
        reflection = 30 * np.exp(-((xx - 541) / 54) ** 2 - ((yy - 175) / 31) ** 2)
        surface += reflection[..., None]
        lead_colour, paint_colour = (54, 55, 57), (68, 34, 18)
        broken_colour = (30, 29, 27)
        outside = (54, 60, 66)
    surface[~glass] = outside
    surface[lead] = lead_colour
    surface[paint & glass & ~lead] = paint_colour
    surface[crack & glass & ~lead] *= .51
    if exposure.stage == "before":
        surface[opening] = broken_colour
    else:
        surface[opening] = (136, 161, 171) if exposure.mode == "transmitted" else (99, 124, 133)
        repaired_edge = opening & (gaussian_filter(opening.astype(float), .85) < .96)
        surface[repaired_edge] *= .50
        cleaned = (xx > 461) & (xx < 510) & (yy > 273) & (yy < 331) & glass & ~lead
        surface[cleaned] = surface[cleaned] * [1.18, 1.035, .98]
    surface += ((grain + flow) * (glass & ~lead))[..., None]
    surface = np.rint(np.clip(surface, 0, 255)).astype(np.uint8)
    surface = _move(surface, exposure.offset, outside)

    image = Image.fromarray(surface)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=14)
    draw.text((25, 469), "GA-01  /  SYNTHETIC STUDY PANEL", fill=(188, 194, 198), font=font)
    for x in range(533, 654, 12):
        draw.line((x, 470, x, 480 if x % 24 == 5 else 476), fill=(182, 188, 186), width=1)
    draw.line((533, 480, 653, 480), fill=(182, 188, 186))

    mask = np.ones((HEIGHT, WIDTH), dtype=bool)
    dx, dy = exposure.offset
    if dx > 0:
        mask[:, :dx] = False
    elif dx < 0:
        mask[:, dx:] = False
    if dy > 0:
        mask[:dy, :] = False
    elif dy < 0:
        mask[dy:, :] = False
    for left, top, right, bottom in exposure.holes:
        mask[top:bottom, left:right] = False
    return np.array(image), mask


def _png(array):
    output = BytesIO()
    Image.fromarray(array).save(output, "PNG")
    return output.getvalue()


def survey_frames():
    geometry = _scene()
    frames = []
    for capture in EXPOSURES:
        photo, valid = _render(capture, geometry)
        metadata = Scene.read({
            "name": capture.name, "captured_at": capture.at, "instrument": "GA-01 procedural camera",
            "orientation": "upright", "light_mode": capture.mode, "stage": capture.stage,
            "specimen_kind": "panel-survey" if capture.stage == "before" else "repair-check",
            "specimen_part": "panel-face", "mm_per_pixel": .24,
            "notes": "Synthetic geometry and independently seeded lighting; common panel grid, with separate support masks.",
        }, synthetic=True)
        source = _png(photo)
        mask = _png(valid.astype(np.uint8) * 255)
        frames.append(Frame(photo, valid, metadata, source, mask))
    return frames
