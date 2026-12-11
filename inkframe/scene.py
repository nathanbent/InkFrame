"""A small flat-colour landscape that matches the weather, drawn from shapes.

It uses only the panel's solid colours, so it stays crisp (a photo would be
dithered into speckles). The sky is left white for text to sit on.
"""
import math

from .display import BLACK, BLUE, GREEN, ORANGE, RED, WHITE, YELLOW
from .modes.weather import _cloud, _moon, _sun

GROUND = 42     # height of the strip at the bottom that is always solid ground


def draw_scene(d, kind, night, box):
    """Draw the scene in box (x0, y0, x1, y1). Returns the colour of the ground strip,
    so the caller can pick a text colour that shows up on it."""
    x0, y0, x1, y1 = box
    w = x1 - x0
    wide = w >= 400
    snowy = kind == "snow"
    ground = WHITE if snowy else BLUE if night else GREEN
    top = y1 - GROUND

    # --- sky ---
    if kind in ("clear", "partly"):
        if night:
            _moon(d, x0 + 62, y0 + 50, 26)
            for sx, sy, r in ((0.03, 0.62, 4), (0.30, 0.04, 3), (0.62, 0.30, 4), (0.74, 0.10, 3),
                              (0.90, 0.36, 5), (0.97, 0.12, 3)):
                if sy < 0.09 or not 115 < w * sx < 275:     # keep clear of the temperature
                    _star(d, x0 + w * sx, y0 + (top - y0) * sy, r)
        else:
            _sun(d, x0 + 62, y0 + 54, 27)
        if kind == "partly":
            _cloud(d, x0 + 40, y0 + 44, 84)
            if wide:
                _cloud(d, x1 - 104, y0 + 8, 70)
    else:
        _cloud(d, x0 + 12, y0 + 6, 104)
        if wide:
            _cloud(d, x1 - 122, y0 + 2, 84)
        spots = [(x0 + 12, 104, y0 + 80)] + ([(x1 - 122, 84, y0 + 64)] if wide else [])
        for cx, cs, cy in spots:
            if kind in ("rain", "storm"):
                for i in range(5):
                    bx = cx + cs * (0.24 + i * 0.14)
                    for yy in range(int(cy), top - 2, 22):
                        d.line((bx, yy, bx - 5, yy + 12), fill=BLUE, width=3)
            elif kind == "snow":
                for i in range(5):
                    bx = cx + cs * (0.22 + i * 0.14)
                    for n, yy in enumerate(range(int(cy) + (8 if i % 2 else 0), top + 6, 18)):
                        d.ellipse((bx - 3, yy - 3, bx + 3, yy + 3), fill=BLUE)
        if kind == "storm":
            bx, by = x0 + 66, y0 + 70
            d.polygon([(bx + 4, by), (bx - 14, by + 26), (bx - 2, by + 26), (bx - 12, by + 50),
                       (bx + 16, by + 18), (bx + 4, by + 18)], fill=YELLOW, outline=BLACK)

    # --- land: two rolling hills, a few pines and a house ---
    def back(x):
        t = (x - x0) / w
        return top - 4 - (16 if wide else 8) * max(0.0, math.sin((t - 0.68) * math.pi / 0.64)) ** 2 \
            - 3 * math.sin(t * 9)

    def front(x):
        t = (x - x0) / w
        return top + 2 - 9 * math.sin(t * math.pi * 1.25 + 0.5) ** 2

    # Narrow panels keep the scenery to the right-hand edge, clear of the weather label.
    hx = x0 + w * (0.84 if wide else 0.9)
    _house(d, hx, back(hx) + 3, night)
    for t, s in ((0.74, 20), (0.79, 26), (0.95, 22)) if wide else ((0.99, 20),):
        _pine(d, x0 + w * t, back(x0 + w * t) + 3, s)
    for crest in (back, front):
        pts = [(x, crest(x)) for x in range(int(x0), int(x1) + 1, 4)] + [(x1, crest(x1))]
        d.polygon(pts + [(x1, y1), (x0, y1)], fill=ground)
        d.line(pts, fill=BLACK, width=2)
        if crest is back:
            for t, s in ((0.06, 24), (0.12, 18)):
                _pine(d, x0 + w * t, front(x0 + w * t) + 3, s)
    if snowy:
        d.line((x0, y1, x1, y1), fill=BLACK)
    if kind == "fog":
        # Bands of mist lying across the hills.
        for n, yy in enumerate((top - 12, top - 1, top + 10)):
            off = 16 if n % 2 else 0
            d.line((x0 + 6 + off, yy, x1 - 24 + off, yy), fill=WHITE, width=5)
            if n == 0:
                d.line((x0 + 6, yy, x1 - 24, yy), fill=BLACK, width=1)
    return ground


def _star(d, cx, cy, r):
    d.polygon([(cx, cy - r), (cx + r * 0.3, cy - r * 0.3), (cx + r, cy), (cx + r * 0.3, cy + r * 0.3),
               (cx, cy + r), (cx - r * 0.3, cy + r * 0.3), (cx - r, cy), (cx - r * 0.3, cy - r * 0.3)],
              fill=ORANGE)


def _pine(d, cx, base, s):
    d.rectangle((cx - 1, base - s * 0.25, cx + 1, base), fill=BLACK)
    d.polygon([(cx, base - s), (cx + s * 0.36, base - s * 0.2), (cx - s * 0.36, base - s * 0.2)],
              fill=GREEN, outline=BLACK)


def _house(d, cx, base, night):
    d.rectangle((cx - 12, base - 15, cx + 12, base), fill=WHITE, outline=BLACK)
    d.polygon([(cx - 16, base - 15), (cx, base - 28), (cx + 16, base - 15)], fill=RED, outline=BLACK)
    d.rectangle((cx + 2, base - 11, cx + 8, base - 5), fill=YELLOW if night else WHITE,
                outline=BLACK)
    d.rectangle((cx - 8, base - 10, cx - 3, base), fill=BLACK)
