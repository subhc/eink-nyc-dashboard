"""Unframed, high-contrast weather and transit for the HINK-E075A07-A0."""

from datetime import datetime
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

from settings import CONFIG, ROOT, ZONE
from symbols import INK, PAPER, RED, brownstones, weather_mark

SIZE = (880, 528)
LAYOUT = CONFIG["layout"]
WEATHER = CONFIG["weather"]
SCHEDULE = CONFIG["schedule"]
TRANSIT = CONFIG["transit"]
MIN_SIZE = LAYOUT["minimum_font_size"]
SANS = ROOT / LAYOUT["font"]


@lru_cache(maxsize=80)
def face(size, weight):
    font = ImageFont.truetype(SANS, size)
    font.set_variation_by_axes([weight, 100, 12, 500])
    return font


def clock(when):
    return when.strftime("%H:%M" if LAYOUT["clock_24h"] else "%-I:%M")


def meridiem(when):
    return "" if LAYOUT["clock_24h"] else when.strftime("%p")


def short_condition(condition):
    # Keep even the longest WeatherKit condition legible beside a 3-digit high.
    return {
        "Scattered thunderstorms": "T-storms",
        "Isolated thunderstorms": "T-storms",
        "Thunderstorms": "T-storms",
        "Isolated showers": "Showers",
        "Freezing drizzle": "Icy drizzle",
    }.get(condition, condition)


class Page:
    def __init__(self):
        self.image = Image.new("RGB", SIZE, PAPER)
        self.draw = ImageDraw.Draw(self.image)

    def label(self, x, y, text, size, width, align="left", weight=750, color=INK):
        if not text:
            return
        # Center the visible ink vertically. Keep the baselines of digits aligned.
        size = max(MIN_SIZE, size)
        while True:
            font = face(2 * size, weight)
            left, top, right, bottom = font.getbbox(text)
            length = (right - left + 1) // 2
            if length <= width:
                break
            if size == MIN_SIZE:
                if len(text) <= 1:
                    raise ValueError("Text area too narrow for a single glyph")
                text = text[:-2].rstrip() + "…"
                continue
            size -= 1
        height = (bottom - top + 1) // 2
        alpha = Image.new("L", (length * 2, height * 2), 0)
        ImageDraw.Draw(alpha).text((-left, -top), text, font=font, fill=255)
        alpha = alpha.resize((length, height), Image.Resampling.LANCZOS)
        x -= {"left": 0, "center": length // 2, "right": length}[align]
        self.image.paste(color, (x, y - height // 2, x + length, y - height // 2 + height), alpha)

    def mark(self, x, y, item, daylight):
        self.image.paste(weather_mark(item.condition, daylight), (x - 24, y - 24))

    def conditions(self, now, weather):
        self.label(
            24, 33, CONFIG["location"]["name"], 34, LAYOUT["icon_x"] - 36, weight=840, color=RED
        )
        self.label(
            503,
            34,
            now.strftime(LAYOUT["date_format"]),
            23,
            min(182, 495 - LAYOUT["icon_x"] - LAYOUT["icon_size"]),
            "right",
            790,
        )
        if not weather:
            self.label(25, 130, "Weather unavailable", 32, 445)
            return
        unit = WEATHER["primary_unit"]
        primary, secondary = f"{weather.temperature}°F", f"{weather.celsius}°C"
        if unit == "C":
            primary, secondary = secondary, primary
        self.label(90, 91, primary, 58, 128, "center", 790)
        self.label(90, 139, secondary, 33, 125, "center", 810, RED)
        self.label(180, 96, short_condition(weather.condition), 27, 180, weight=840, color=RED)
        self.label(92, 179, f"Feels like {weather.feels}°{unit}", 21, 147, "center", 800)
        self.label(180, 134, f"Wind {weather.wind} {WEATHER['wind_unit']}", 22, 180, weight=800)
        if weather.next_sun:
            event, when = weather.next_sun
            self.label(180, 172, f"{event} {clock(when)} {meridiem(when)}", 22, 180, weight=850)
        if LAYOUT["show_brownstones"]:
            self.image.paste(brownstones(), (364, 65))
        sky = weather_mark(weather.condition, weather.daylight, RED)
        size = LAYOUT["icon_size"]
        self.image.paste(
            sky.resize((size, size), Image.Resampling.NEAREST), (LAYOUT["icon_x"], LAYOUT["icon_y"])
        )

        self.draw.line((529, 22, 529, 186), INK, 2)
        for i, day in enumerate(weather.days):
            y = 45 + 59 * i
            self.label(554, y, day.date.strftime("%a"), 26, 61, weight=770)
            self.mark(646, y, day, True)
            self.label(735, y, f"{day.chance}%", 22, 63, "right", 800)
            self.label(792, y, f"{day.high}°", 27, 53, "right", 850)
            self.draw.line((797, y + 10, 804, y - 10), RED, 3)
            self.label(854, y, f"{day.low}°", 25, 47, "right", 760)
        if not weather.days:
            self.label(697, 102, "No daily forecast", 24, 302, "center")

    def divider(self, center):
        for y, offset in ((center - 5, 0), (center + 1, 6)):
            for x in range(27 + offset, 852, 12):
                self.draw.rounded_rectangle((x, y, x + 3, y + 3), radius=1, fill=INK)

    def hours(self, weather):
        self.divider(208)
        if not weather or not weather.hours:
            self.label(440, 270, "Hourly forecast unavailable", 26, 810, "center")
            return
        for i, hour in enumerate(weather.hours):
            x = 76 + i * 104
            self.label(
                x,
                232,
                hour.start.strftime("%H:00" if LAYOUT["clock_24h"] else "%-I %p"),
                22,
                94,
                "center",
                800,
            )
            if hour.chance >= WEATHER["show_chance_from"]:
                self.mark(x - 28, 271, hour, hour.daylight)
                self.label(x + 21, 271, f"{hour.chance}%", 22, 55, "center", 800)
            else:
                self.mark(x, 271, hour, hour.daylight)
            self.label(x, 311, f"{hour.temperature}°", 28, 94, "center", 800)

    def clock_and_trains(self, next_update, trains):
        self.divider(336)
        self.draw.line((280, 356, 280, 508), INK, 2)

        self.label(140, 375, LAYOUT["update_label"], 26, 224, "center", 740)
        digits = clock(next_update)
        size = 81 if len(digits) == 4 else 67
        width = round(face(size * 2, 800).getlength(digits) / 2)
        left = 140 - (width + (0 if LAYOUT["clock_24h"] else 51)) // 2
        self.label(left, 434, digits, size, width + 2, weight=800)
        self.label(
            left + width + 9,
            434 + round((size - 25) * 0.35),
            meridiem(next_update),
            25,
            42,
            weight=800,
        )
        self.label(140, 495, f"Updates every {SCHEDULE['minutes']} min", 22, 231, "center", 800)

        self.draw.ellipse((305, 353, 353, 401), fill=LAYOUT["route_color"])
        self.label(329, 377, TRANSIT["route"], 41, 43, "center", 950, PAPER)
        self.label(369, 377, TRANSIT["station"], 34, 485, weight=800)
        for direction, y, sign in (("Uptown", 438, -1), ("Downtown", 493, 1)):
            arrow = LAYOUT["down_arrow" if sign == 1 else "up_arrow"]
            self.draw.line((329, y - 14, 329, y + 14), arrow, 5)
            self.draw.line(
                [(317, y + 2 * sign), (329, y + 14 * sign), (341, y + 2 * sign)],
                fill=arrow,
                width=5,
                joint="curve",
            )
            times = trains.get(direction) if trains is not None else None
            if not times:
                status = "No arrivals listed" if times == [] else "Estimates unavailable"
                self.label(369, y, status, 27, 485)
                continue
            for i, right in enumerate((506, 680, 854)):
                if i >= len(times):
                    self.label(right - 60, y, "—", 32, 92, "center")
                    continue
                eta = datetime.fromtimestamp(times[i], ZONE)
                self.label(right - 39, y, clock(eta), 41, 112, "right", 800)
                self.label(right, y + 7, meridiem(eta), 19, 35, "right", 790)


def next_refresh(now: datetime, schedule: dict = SCHEDULE) -> datetime:
    """Target the next scheduled run, even while this panel is still refreshing."""
    period = schedule["minutes"] * 60
    adjusted = int(now.timestamp()) + schedule["lead_seconds"]
    return datetime.fromtimestamp((adjusted // period + 1) * period, ZONE)


def render(now, weather, trains):
    page = Page()
    page.conditions(now, weather)
    page.hours(weather)
    page.clock_and_trains(next_refresh(now), trains)
    return page.image


def separate(canvas):
    if canvas.size != SIZE:
        raise ValueError(f"Invalid frame size {canvas.size}")
    r, g, _ = canvas.split()
    # Moderate thresholding preserves stems without a gray dither pattern.
    black = r.point(lambda p: 255 if p >= LAYOUT["black_threshold"] else 0, mode="1")
    red = ImageChops.subtract(r, g).point(
        lambda p: 0 if p >= LAYOUT["red_threshold"] else 255, mode="1"
    )
    red = ImageChops.logical_or(red, ImageChops.invert(black))
    return black, red


def preview(black, red):
    frame = Image.new("RGB", SIZE, PAPER)
    frame.paste(INK, (0, 0, *SIZE), ImageChops.invert(black))
    frame.paste(RED, (0, 0, *SIZE), ImageChops.invert(red))
    return frame
