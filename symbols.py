"""Original, pixel-aligned weather marks and a row of brownstones."""

from math import cos, pi, sin

from PIL import Image, ImageDraw

INK, PAPER, RED = "#000000", "#ffffff", "#ff0000"


def star(draw, x, y, r, color):
    t = max(1, r // 3)
    draw.polygon(
        [
            (x, y - r),
            (x + t, y - t),
            (x + r, y),
            (x + t, y + t),
            (x, y + r),
            (x - t, y + t),
            (x - r, y),
            (x - t, y - t),
        ],
        fill=color,
    )


def sun(draw, x, y, accent):
    for n in range(8):
        a = n * pi / 4
        draw.line(
            [(round(x + r * cos(a)), round(y + r * sin(a))) for r in (15, 20)], fill=INK, width=3
        )
    draw.ellipse((x - 11, y - 11, x + 11, y + 11), fill=accent)


def moon(draw, x, y):
    draw.ellipse((x - 16, y - 16, x + 16, y + 16), fill=INK)
    draw.ellipse((x - 6, y - 22, x + 23, y + 7), fill=PAPER)
    for dx, dy, radius in ((1, -13, 3), (14, -17, 4), (11, -3, 4)):
        star(draw, x + dx, y + dy, radius, RED)


def cloud(draw, base):
    for margin, color in ((0, INK), (3, PAPER)):
        m = margin
        for x, r in ((12, 9), (23, 14), (36, 9)):
            draw.ellipse((x - r + m, base - 2 * r + m, x + r - m, base - m), fill=color)
        draw.rectangle((12, base - 11, 36, base - m), fill=color)


def weather_mark(condition, daylight, accent=INK):
    icon = Image.new("RGB", (48, 48), PAPER)
    draw = ImageDraw.Draw(icon)
    code = condition.lower()
    if code in ("clear", "sunny", "hot", "frigid"):
        if daylight:
            sun(draw, 24, 24, accent)
        else:
            moon(draw, 23, 25)
    elif code in ("mostly clear", "mostly sunny"):
        if daylight:
            draw.ellipse((3, 4, 29, 30), fill=accent)
        else:
            moon(draw, 19, 20)
        draw.ellipse((11, 21, 46, 45), fill=PAPER)
        draw.ellipse((18, 23, 37, 42), fill=INK)
        draw.rounded_rectangle((11, 29, 44, 42), radius=7, fill=INK)
        draw.ellipse((21, 26, 34, 39), fill=PAPER)
        draw.rounded_rectangle((14, 32, 41, 39), radius=4, fill=PAPER)
    elif code == "partly cloudy":
        if daylight:
            draw.ellipse((4, 3, 26, 25), fill=accent)
        else:
            draw.ellipse((3, 3, 27, 27), fill=INK)
            draw.ellipse((11, 0, 30, 19), fill=PAPER)
        draw.ellipse((7, 13, 38, 44), fill=PAPER)
        cloud(draw, 43)
    elif "wind" in code or "breez" in code:
        for x, y, right, side in [(6, 16, 28, -1), (2, 24, 40, -1), (9, 32, 32, 1)]:
            draw.line((x, y, right, y), INK, 3)
            cy = y + side * 5
            start, stop = (180, 450) if side < 0 else (-90, 180)
            draw.arc((right - 6, cy - 6, right + 6, cy + 6), start, stop, INK, 3)
    elif any(word in code for word in ("thunder", "storm", "hurricane", "tornado")):
        cloud(draw, 29)
        draw.polygon(
            [(23, 26), (32, 26), (27, 34), (33, 34), (18, 47), (22, 37), (16, 37)], fill=INK
        )
    elif any(word in code for word in ("snow", "sleet", "flurr", "blizzard", "hail", "wintry")):
        for a in (0, pi / 3, 2 * pi / 3):
            for side in (a, a + pi):
                dx, dy = cos(side), sin(side)
                draw.line((24, 24, 24 + 20 * dx, 24 + 20 * dy), INK, 3)
                for angle in (side - 0.8, side + 0.8):
                    x, y = 24 + 10 * dx, 24 + 10 * dy
                    draw.line((x, y, x + 8 * cos(angle), y + 8 * sin(angle)), INK, 3)
    elif any(word in code for word in ("rain", "drizzle", "shower")):
        cloud(draw, 29)
        for x in (15, 25, 35):
            draw.line((x, 34, x - 4, 44 if "heavy" in code else 41), RED, 4)
    elif any(word in code for word in ("fog", "haze", "smok", "dust", "mist")):
        cloud(draw, 29)
        draw.line((8, 35, 40, 35), INK, 3)
        draw.line((13, 42, 35, 42), INK, 3)
    else:
        cloud(draw, 38)
    return icon


def brownstone(pen, x, top, floors):
    """Three bays, a projecting cornice, arched door and a raised front stoop."""
    # The facade shares a party wall with its neighbor.
    pen.rectangle((x, top + 4, x + 44, 118), fill=PAPER, outline=INK, width=3)
    pen.rectangle((x - 2, top, x + 46, top + 4), fill=RED)
    pen.rectangle((x + 2, top + 7, x + 42, top + 8), fill=RED)
    for dx in (3, 12, 21, 30, 39):
        pen.rectangle((x + dx, top + 4, x + dx + 2, top + 7), fill=RED)
    # Tall sash windows, with a white gap broad enough to print cleanly.
    for row in range(floors):
        y = top + 13 + row * 20
        for dx in (6, 19, 32):
            pen.rectangle((x + dx, y, x + dx + 6, y + 12), fill=INK)
            pen.line((x + dx, y + 5, x + dx + 6, y + 5), fill=PAPER, width=2)
    for dx in (21, 33):
        pen.rectangle((x + dx, 82, x + dx + 5, 97), fill=INK)
        pen.rectangle((x + dx, 108, x + dx + 5, 113), fill=INK)
    pen.line((x + 2, 102, x + 41, 102), fill=INK, width=2)
    d = x + 12
    pen.ellipse((d - 5, 78, d + 5, 89), fill=INK)
    pen.rectangle((d - 5, 84, d + 5, 102), fill=INK)
    pen.line((d - 5, 85, d + 5, 85), PAPER, 2)
    pen.rectangle((d - 8, 102, d + 8, 117), fill=PAPER)
    for step in range(4):
        y = 102 + 4 * step
        pen.line((d - 7, y, d + 7, y), fill=RED, width=2)
    for side in (-1, 1):
        pen.line((d + side * 7, 99, d + side * 9, 118), fill=INK, width=2)


def brownstones():
    scene = Image.new("RGB", (139, 121), PAPER)
    pen = ImageDraw.Draw(scene)
    for x, y in ((12, 10), (67, 16)):
        pen.rectangle((x, y, x + 7, y + 15), fill=INK)
        pen.rectangle((x - 2, y, x + 9, y + 3), fill=INK)
    brownstone(pen, 3, 25, 2)
    brownstone(pen, 47, 30, 2)
    brownstone(pen, 91, 50, 1)
    pen.rectangle((0, 117, 138, 120), fill=INK)
    return scene
