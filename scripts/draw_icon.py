"""Draw the brand icon: python scripts/draw_icon.py custom_components/privacy_data_map/brand"""

import math
import sys

import cairocffi as cairo

SKY = (0x15 / 255, 0x76 / 255, 0xB0 / 255)
AMBER = (0xE3 / 255, 0x9A / 255, 0x1C / 255)
INK = (0x17 / 255, 0x20 / 255, 0x33 / 255)


def house(ctx, x, y, w, h):
    """House with pitched roof; (x,y) top-left of the bounding box."""
    roof = h * 0.42
    r = w * 0.06
    ctx.new_path()
    ctx.move_to(x + w / 2, y)
    ctx.line_to(x + w, y + roof)
    ctx.line_to(x + w, y + h - r)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.line_to(x + r, y + h)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.line_to(x, y + roof)
    ctx.close_path()


def pin(ctx, cx, cy, rad):
    """Map pin: circle head at (cx,cy) with point below."""
    tip = cy + rad * 2.25
    d = tip - cy
    # tangent points
    t = math.acos(rad / d)
    left = math.pi / 2 + t
    right = math.pi / 2 - t
    ctx.move_to(cx, tip)
    ctx.line_to(cx + rad * math.cos(left), cy + rad * math.sin(left))
    ctx.arc(cx, cy, rad, left, right + 2 * math.pi)
    ctx.close_path()


def draw(ctx, S):
    ctx.scale(S / 256, S / 256)
    # dotted route from the house to the pin
    ctx.set_source_rgb(*AMBER)
    p0, c1, c2, p3 = (150, 214), (196, 214), (218, 170), (212, 136)
    for i in range(4):
        t = i / 3
        x = (
            (1 - t) ** 3 * p0[0]
            + 3 * (1 - t) ** 2 * t * c1[0]
            + 3 * (1 - t) * t**2 * c2[0]
            + t**3 * p3[0]
        )
        y = (
            (1 - t) ** 3 * p0[1]
            + 3 * (1 - t) ** 2 * t * c1[1]
            + 3 * (1 - t) * t**2 * c2[1]
            + t**3 * p3[1]
        )
        ctx.arc(x, y, 8, 0, 2 * math.pi)
        ctx.fill()
    # house
    house(ctx, 6, 72, 134, 176)
    ctx.set_source_rgb(*SKY)
    ctx.fill()
    # door (cut out) where the data leaves
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    dw, dh = 40, 62
    ctx.rectangle(73 - dw / 2, 248 - dh, dw, dh)
    ctx.fill()
    ctx.arc(73, 248 - dh, dw / 2, math.pi, 2 * math.pi)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_OVER)
    # pin
    pin(ctx, 212, 44, 38)
    ctx.set_source_rgb(*AMBER)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    ctx.arc(212, 44, 15, 0, 2 * math.pi)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_OVER)


def render(path, S):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, S, S)
    ctx = cairo.Context(surf)
    draw(ctx, S)
    surf.write_to_png(path)


# Draws custom_components/privacy_data_map/brand/icon.png (256px) and icon@2x.png (512px). Colours match the site (styles.css).
if __name__ == "__main__":
    out = sys.argv[1]
    render(f"{out}/icon.png", 256)
    render(f"{out}/icon@2x.png", 512)
