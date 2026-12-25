"""Unframed, high-contrast weather and transit for the HINK-E075A07-A0."""

from datetime import datetime
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

from settings import CONFIG, ROOT, ZONE
from symbols import INK, PAPER, RED, brownstones, weather_mark

SIZE = (880, 528)
LAYOUT = CONFIG["layout"]
WEATHER = CONFIG["weather"]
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

    def label(
        self,
        x,
        y,
        text,
        size,
        width,
        align="left",
        weight=750,
        color=INK,
        *,
        minimum=MIN_SIZE,
        cap_center=False,
    ):
        if not text:
            return
        # Center the visible ink vertically. Keep the baselines of digits aligned.
        size = max(minimum, size)
        while True:
            font = face(2 * size, weight)
            left, top, right, bottom = font.getbbox(text)
            length = (right - left + 1) // 2
            if length <= width:
                break
            if size == minimum:
                if len(text) <= 1:
                    raise ValueError("Text area too narrow for a single glyph")
                text = text[:-2].rstrip() + "…"
                continue
            size -= 1
        height = (bottom - top + 1) // 2
        alpha = Image.new("L", (length * 2, height * 2), 0)
        ImageDraw.Draw(alpha).text((-left, -top), text, font=font, fill=255)
        alpha = alpha.resize((length, height), Image.Resampling.LANCZOS)
        if align == "ink_left":
            # Ignore the font's side bearing when lining up text on a shared left edge.
            threshold = LAYOUT["red_threshold"] if color == RED else 256 - LAYOUT["black_threshold"]
            bounds = alpha.point(lambda a: 255 if a >= threshold else 0).getbbox()
            if bounds:
                x -= bounds[0]
        else:
            x -= {"left": 0, "center": length // 2, "right": length}[align]
        if cap_center:
            _, cap_top, _, cap_bottom = font.getbbox("H")
            cap_height = (cap_bottom - cap_top + 1) // 2
            paste_y = y - cap_height // 2 + int((top - cap_top) / 2)
        else:
            paste_y = y - height // 2
        self.image.paste(color, (x, paste_y, x + length, paste_y + height), alpha)

    def top_label(self, x, top_y, text, size, width, align="left", weight=750, color=INK):
        # Crop to thresholded ink so the topmost visible pixel lands exactly at top_y.
        line = Page()
        line.label(0, 40, text, size, width, "left", weight, color)
        strip = line.image.crop((0, 0, width + 16, 80))
        if color == RED:
            mask = strip.getchannel("G").point(
                lambda v: 255 if 255 - v >= LAYOUT["red_threshold"] else 0
            )
        else:
            mask = strip.getchannel("R").point(
                lambda v: 255 if v < LAYOUT["black_threshold"] else 0
            )
        ink = mask.getbbox()
        if not ink:
            return (x, top_y, x, top_y)
        crop = strip.crop(ink)
        px = x - crop.width if align == "right" else x
        self.image.paste(crop, (px, top_y))
        return (px, top_y, px + crop.width - 1, top_y + crop.height - 1)

    def mark(self, x, y, item, daylight):
        self.image.paste(weather_mark(item.condition, daylight), (x - 24, y - 24))

    def conditions(self, now, weather):
        header_top = LAYOUT["icon_y"]
        building_x = 180
        self.top_label(
            24, header_top, now.strftime(LAYOUT["date_format"]), 23, 150, "left", 790, INK
        )
        title_box = self.top_label(
            building_x,
            header_top,
            CONFIG["location"]["name"],
            34,
            LAYOUT["icon_x"] - building_x - 12,
            "left",
            840,
            RED,
        )
        if not weather:
            self.label(25, 130, "Weather unavailable", 32, 445)
            return
        unit = WEATHER["primary_unit"]
        primary, secondary = f"{weather.temperature}°F", f"{weather.celsius}°C"
        if unit == "C":
            primary, secondary = secondary, primary
        self.label(90, 82, primary, 58, 128, "center", 790)
        self.label(90, 134, secondary, 33, 125, "center", 810, RED)
        self.label(
            90, 183, f"Feels like {weather.feels}°{unit}", 20, 134, "center", 800, cap_center=True
        )
        if LAYOUT["show_brownstones"]:
            self.image.paste(brownstones(), (building_x, 69))

        condition = short_condition(weather.condition)
        cond_top = title_box[3] + 1 + LAYOUT["rain_gap"]
        cond_right = max(title_box[2] + 1, building_x + 170)
        self.top_label(
            cond_right,
            cond_top,
            condition,
            26,
            cond_right - building_x,
            "right",
            840,
            RED,
        )

        sky = weather_mark(weather.condition, weather.daylight, RED)
        is_rain = any(word in condition.lower() for word in ("rain", "drizzle", "shower"))
        size = LAYOUT["rain_icon_size"] if is_rain else LAYOUT["icon_size"]
        icon = sky.resize((size, size), Image.Resampling.NEAREST)
        ink = ImageChops.invert(icon.convert("L")).getbbox()
        self.image.paste(icon.crop(ink), (517 - size + ink[0], header_top))

        details_x, value_x = 332, 433
        uv_y, wind_y, sun_y = 128, 155, 182
        label_w, value_w = value_x - details_x - 4, 522 - value_x
        uv = str(weather.uv_index) if weather.uv_index is not None else "—"
        self.label(details_x, uv_y, "UV Index", 22, label_w, "ink_left", 800, cap_center=True)
        self.label(value_x, uv_y, uv, 22, value_w, "ink_left", 800, cap_center=True)
        self.label(details_x, wind_y, "Wind", 22, label_w, "ink_left", 800, cap_center=True)
        self.label(
            value_x,
            wind_y,
            f"{weather.wind} {WEATHER['wind_unit']}",
            22,
            value_w,
            "ink_left",
            800,
            cap_center=True,
        )
        if weather.next_sun:
            event, when = weather.next_sun
            self.label(details_x, sun_y, event, 22, label_w, "ink_left", 850, cap_center=True)
            self.label(
                value_x,
                sun_y,
                f"{clock(when)} {meridiem(when)}".strip(),
                22,
                value_w,
                "ink_left",
                850,
                cap_center=True,
            )

        self.draw.line((529, header_top, 529, 189), INK, 2)
        for i, day in enumerate(weather.days):
            y = 38 + 65 * i
            self.label(576, y, str(day.date.day), 24, 32, "right", 770)
            self.label(582, y, day.date.strftime("%a"), 24, 55, weight=770)
            self.mark(659, y, day, True)
            self.label(
                711, y, f"{day.chance}%", LAYOUT["chance_size"], 49, "center", 900, minimum=10
            )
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
                self.mark(x - 23, 271, hour, hour.daylight)
                self.label(
                    x + 2,
                    271,
                    f"{hour.chance}%",
                    LAYOUT["chance_size"],
                    46,
                    "left",
                    900,
                    minimum=10,
                )
            else:
                self.mark(x, 271, hour, hour.daylight)
            self.label(x, 311, f"{hour.temperature}°", 28, 94, "center", 800)

    def trains(self, trains):
        self.divider(336)
        direction = TRANSIT["direction"]
        times = trains.get(direction) if trains is not None else None
        configured = list(dict.fromkeys([TRANSIT["route"], *TRANSIT["extra_routes"]]))
        present = {a.route for a in times or [] if a.route}
        routes = [r for r in configured if r in present] + sorted(present - set(configured))
        if not routes:
            routes = [TRANSIT["route"]]
        for idx, route in enumerate(routes):
            bx = 24 + idx * 54
            self.draw.ellipse((bx, 351, bx + 48, 399), fill=LAYOUT["route_color"])
            self.label(bx + 24, 375, route, 41, 43, "center", 950, PAPER)
        marked = any(a.scheduled for a in times or [])
        station_x = 24 + len(routes) * 54 + 10
        station_width = (546 if marked else 674) - station_x
        self.label(station_x, 375, TRANSIT["station"], 34, station_width, weight=800)
        x = 574 if marked else 707
        sign = -1 if direction == "Uptown" else 1
        color = LAYOUT["up_arrow" if sign == -1 else "down_arrow"]
        self.draw.line((x, 361, x, 389), color, 5)
        self.draw.line(
            [(x - 11, 375 + sign * 3), (x, 375 + sign * 14), (x + 11, 375 + sign * 3)],
            fill=color,
            width=5,
            joint="curve",
        )
        self.label(x + 21, 375, direction, 26, 119, weight=850, color=color)
        if marked:
            self.label(855, 375, "* Scheduled", 19, 135, "right", 700)
        if not times:
            self.label(
                440,
                460,
                "No arrivals listed" if times == [] else "Estimates unavailable",
                30,
                810,
                "center",
            )
            return
        items = []
        for arrival in times:
            eta = datetime.fromtimestamp(arrival.timestamp, ZONE)
            text = clock(eta) + meridiem(eta).lower() + ("*" if arrival.scheduled else "")
            items.append((arrival.route or TRANSIT["route"], text))
        self.arrival_grid(items)

    def arrival_grid(self, items):
        primary = TRANSIT["route"]
        entries = [(primary, t) if isinstance(t, str) else t for t in items]
        # Choose the fewest rows that preserve the largest common type size.
        best_size = 0
        for rows in range(1, min(4, len(entries)) + 1):
            columns = (len(entries) + rows - 1) // rows
            width = 832 // columns - 10
            size = min(48, 100 // rows)
            while size > best_size:
                font = face(size * 2, 800)
                sup_size = max(14, round(size * 0.52))
                sup_font = face(sup_size * 2, 900)
                if all(
                    font.getlength(t) / 2
                    + (2 + sup_font.getlength(r) / 2 if r != primary else 0)
                    <= width - 1
                    for r, t in entries
                ):
                    best_size, best_rows, best_columns = size, rows, columns
                    break
                size -= 1
        # All times share the same hour. A common left edge keeps the
        # colon fixed even when an asterisk or red route superscript extends a label.
        font = face(best_size * 2, 800)
        sup_size = max(14, round(best_size * 0.52))
        sup_font = face(sup_size * 2, 900)

        def entry_width(route, text):
            left_b, _, right_b, _ = font.getbbox(text)
            w = (right_b - left_b + 1) // 2
            if route != primary:
                sl, _, sr, _ = sup_font.getbbox(route)
                w += 2 + (sr - sl + 1) // 2
            return w

        cell_width = max(entry_width(r, t) for r, t in entries)
        _, t_top, _, t_bot = font.getbbox("2:00am")
        time_h = (t_bot - t_top + 1) // 2
        for i, (route, text) in enumerate(entries):
            row, column = divmod(i, best_columns)
            x = round(24 + (column + 0.5) * 832 / best_columns)
            y = round(403 + (row + 0.5) * 116 / best_rows)
            left = x - cell_width // 2
            self.label(
                left,
                y,
                text,
                best_size,
                832 // best_columns - 8,
                "left",
                800,
                minimum=best_size,
            )
            if route != primary:
                l_b, _, r_b, _ = font.getbbox(text)
                text_w = (r_b - l_b + 1) // 2
                sup_y = y - time_h // 2 + round(sup_size * 0.25)
                self.label(
                    left + text_w + 2,
                    sup_y,
                    route,
                    sup_size,
                    36,
                    "left",
                    900,
                    RED,
                    minimum=12,
                )


def render(now, weather, trains):
    page = Page()
    page.conditions(now, weather)
    page.hours(weather)
    page.trains(trains)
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
