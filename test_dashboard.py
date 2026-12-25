import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from PIL import Image, ImageChops

from feeds import Arrival, arrivals, gtfs, parse_apple
from panel import buffers
from screen import SIZE, preview, render, separate
from settings import ZONE as NY


class DashboardTest(unittest.TestCase):
    @patch("feeds.PLATFORM", "132N")
    def test_future_ones_by_platform(self):
        from feeds import TRANSIT

        now = int(datetime(2026, 12, 23, 18, tzinfo=NY).timestamp())
        feed = gtfs.FeedMessage()
        feed.header.gtfs_realtime_version = "1.0"
        feed.header.timestamp = now
        for i, (route, stop, seconds) in enumerate(
            [
                ("1", "132N", 122),
                ("2", "132N", 55),
                ("1", "132S", 56),
                ("1", "132N", -15),
                ("1", "132N", 5),
                ("1", "132N", 60),
                ("1", "132N", 70),
                ("1", "132N", 100),
                ("1", "132N", 222),
                ("1", "132N", 700),
                ("1", "132N", 0),
                ("1", "132N", 3599),
                ("1", "132N", 3600),
                ("1", "132S", 135),
                ("1", "132S", 76),
                ("1", "132S", 175),
                ("1", "132S", 60),
                ("1", "132S", 70),
                ("2", "132S", 84),
                ("1", "128S", 55),
            ]
        ):
            update = feed.entity.add(id=str(i)).trip_update
            update.trip.route_id = route
            update.trip.trip_id = str(i)
            call = update.stop_time_update.add(stop_id=stop)
            call.arrival.time = now + seconds
            if seconds == 60:
                update.trip.schedule_relationship = gtfs.TripDescriptor.CANCELED
            if seconds == 70:
                call.schedule_relationship = gtfs.TripUpdate.StopTimeUpdate.SKIPPED
        data = feed.SerializeToString()
        with patch.dict(TRANSIT, extra_routes=[]):
            self.assertEqual(
                arrivals(data, now),
                {
                    "Uptown": [Arrival(now + t) for t in (0, 5, 100, 122, 222, 700, 3599)],
                },
            )
            with self.assertRaises(ValueError):
                arrivals(data, now + 121)

    def test_polarity_and_dimensions(self):
        frame = Image.new("RGB", SIZE, "white")
        frame.putpixel((0, 0), (0, 0, 0))
        frame.putpixel((1, 0), (255, 0, 0))
        b, r = buffers(*separate(frame))
        self.assertEqual((len(b), len(r), b[0], r[0]), (58080, 58080, 0x7F, 0x40))
        with self.assertRaises(ValueError):
            separate(frame.resize((1760, 1056)))
        with self.assertRaises(ValueError):
            buffers(separate(frame)[0], separate(frame)[0])

    def forecast(self, now):
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        return parse_apple(
            {
                "currentWeather": dict(
                    asOf=now.isoformat(),
                    temperature=0,
                    temperatureApparent=-5,
                    windSpeed=16.1,
                    uvIndex=0,
                    conditionCode="PartlyCloudy",
                    daylight=False,
                ),
                "forecastHourly": {
                    "hours": [
                        dict(
                            forecastStart=(hour + timedelta(hours=i)).isoformat(),
                            temperature=6,
                            conditionCode="Rain",
                            precipitationChance=1,
                            daylight=False,
                        )
                        for i in range(12, -6, -1)
                    ]
                },
                "forecastDaily": {
                    "days": [
                        dict(
                            forecastStart=(midnight + timedelta(days=i)).isoformat(),
                            temperatureMax=20,
                            temperatureMin=4,
                            conditionCode="MostlyClear",
                            sunrise=(midnight + timedelta(days=i, hours=7)).isoformat(),
                            sunset=(midnight + timedelta(days=i, hours=17)).isoformat(),
                            precipitationChance=0.7,
                        )
                        for i in range(6)
                    ]
                },
            },
            now.timestamp(),
        )

    def test_forecast_crosses_local_midnight(self):
        now = datetime(2026, 12, 31, 22, 57, tzinfo=NY)
        weather = self.forecast(now)
        self.assertEqual([h.start.hour for h in weather.hours], [23, 0, 1, 2, 3, 4, 5, 6])
        self.assertEqual([d.date.day for d in weather.days], [1, 2, 3])
        self.assertEqual(
            (weather.days[0].high, weather.days[0].low, weather.days[0].chance), (68, 39, 70)
        )
        self.assertEqual(weather.next_sun, ("Sunrise", datetime(2027, 1, 1, 7, tzinfo=NY)))

    def test_daylight_saving(self):
        fall = self.forecast(datetime(2026, 11, 1, 0, 45, tzinfo=NY))
        spring = self.forecast(datetime(2026, 3, 8, 0, 45, tzinfo=NY))
        self.assertEqual([h.start.hour for h in fall.hours], [1, 1, 2, 3, 4, 5, 6, 7])
        self.assertEqual([h.start.hour for h in spring.hours], [1, 3, 4, 5, 6, 7, 8, 9])

    def test_hour_boundary(self):
        from feeds import hour_window

        six = int(datetime(2026, 12, 23, 18, tzinfo=NY).timestamp())
        for offset in (-30, 0, 31, 3569):
            self.assertEqual(hour_window(six + offset), (six, six + 3600))
        self.assertEqual(hour_window(six + 3570), (six + 3600, six + 7200))

    def test_full_width_arrivals(self):
        from screen import Page

        now = datetime(2026, 12, 25, 23, 58, tzinfo=NY)
        for count in (1, 3, 7, 8, 14, 19, 26):
            times = [Arrival(int(now.timestamp()) + i * 120, i >= 10) for i in range(count)]
            page = Page()
            with patch.object(page, "label", wraps=page.label) as draw:
                page.trains({"Uptown": times, "Downtown": times})
            labels = [call.args[2] for call in draw.call_args_list if ":" in call.args[2]]
            self.assertEqual(len(labels), count)
            self.assertEqual(labels[0], "11:58pm")
            if count > 1:
                self.assertEqual(labels[1], "12:00am")
            if count > 10:
                self.assertTrue(labels[-1].endswith("*"))

    def test_extra_route_superscript_in_red(self):
        from screen import RED, TRANSIT, Page

        now = datetime(2026, 12, 24, 2, 0, tzinfo=NY)
        ts = int(now.timestamp())
        times = [
            Arrival(ts, False, "2"),
            Arrival(ts + 180, False, "1"),
            Arrival(ts + 720, True, "2"),
        ]
        with patch.dict(TRANSIT, extra_routes=["2"]):
            page = Page()
            with patch.object(page, "label", wraps=page.label) as draw:
                page.trains({"Uptown": times})
            frame = preview(*separate(page.image))
        header_routes = [c.args[2] for c in draw.call_args_list if c.args[1] == 375 and c.args[2] in ("1", "2")]
        self.assertEqual(header_routes, ["1", "2"])
        superscripts = [c for c in draw.call_args_list if c.args[2] == "2" and c.args[1] > 400]
        self.assertEqual(len(superscripts), 2)
        for call in superscripts:
            self.assertEqual(call.args[7], RED)
        # Arrival grid has red ink for superscript 2s while 1-only renders have none.
        self.assertIn((255, 0, 0), {c for _, c in frame.crop((24, 405, 856, 520)).getcolors()})
        one_only = Page()
        with patch.dict(TRANSIT, extra_routes=["2"]), patch.object(
            one_only, "label", wraps=one_only.label
        ) as draw_one:
            one_only.trains({"Uptown": [Arrival(ts + 180, False, "1")]})
        header_one = [
            c.args[2] for c in draw_one.call_args_list if c.args[1] == 375 and c.args[2] in ("1", "2")
        ]
        self.assertEqual(header_one, ["1"])
        self.assertNotIn(
            (255, 0, 0),
            {c for _, c in preview(*separate(one_only.image)).crop((24, 405, 856, 520)).getcolors()},
        )

    def test_uv_index_above_wind(self):
        from screen import Page

        now = datetime(2026, 12, 25, 7, 30, tzinfo=NY)
        report = self.forecast(now)
        self.assertEqual(report.uv_index, 0)
        for value, expected in [(0, "0"), (11, "11"), (None, "—")]:
            page = Page()
            with patch.object(page, "label", wraps=page.label) as draw:
                page.conditions(now, replace(report, uv_index=value))
            labels = [call.args[2] for call in draw.call_args_list]
            wind = labels.index("Wind")
            self.assertEqual(labels[wind - 2 : wind], ["UV Index", expected])

    def test_daily_dates(self):
        from screen import Page

        now = datetime(2026, 12, 24, 7, 30, tzinfo=NY)
        page = Page()
        with patch.object(page, "label", wraps=page.label) as draw:
            page.conditions(now, self.forecast(now))
        labels = [c.args[2] for c in draw.call_args_list if c.args[0] in (576, 582)]
        self.assertEqual(labels, ["25", "Fri", "26", "Sat", "27", "Sun"])

    def test_precipitation_size(self):
        from screen import Page

        now = datetime(2026, 12, 25, 7, 30, tzinfo=NY)
        report = self.forecast(now)
        report = replace(report, hours=tuple(replace(hour, chance=100) for hour in report.hours))
        page = Page()
        with patch.object(page, "label", wraps=page.label) as draw:
            page.conditions(now, report)
            page.hours(report)
        sizes = [c.args[3] for c in draw.call_args_list if c.args[2].endswith("%")]
        self.assertEqual(sizes, [17] * (len(report.days) + len(report.hours)))

    def test_weather_and_screen(self):
        now = datetime(2026, 12, 22, 23, 57, tzinfo=NY)
        weather = self.forecast(now)
        self.assertEqual((weather.temperature, weather.feels, weather.wind), (32, 23, 10))
        self.assertEqual(weather.celsius, 0)
        self.assertEqual(weather.condition, "Partly cloudy")
        etas = [Arrival(int(now.timestamp()) + t) for t in (70, 240, 510)]
        for report in (weather, None):
            for trains in (
                None,
                {"Uptown": [], "Downtown": etas[:1]},
                {"Uptown": etas, "Downtown": etas},
            ):
                planes = separate(render(now, report, trains))
                buffers(*planes)
                image = preview(*planes)
                self.assertEqual(image.size, SIZE)
                self.assertEqual(
                    {color for _, color in image.getcolors()},
                    {(255, 0, 0), (0, 0, 0), (255, 255, 255)},
                )

    def test_sky_beside_title(self):
        from PIL import Image

        from symbols import RED, weather_mark

        now = datetime(2026, 12, 22, 22, 10, tzinfo=NY)
        for condition in ("Clear", "Mostly clear", "Partly cloudy", "Cloudy"):
            for daylight in (True, False):
                report = replace(self.forecast(now), condition=condition, daylight=daylight)
                frame = render(now, report, None)
                icon = weather_mark(condition, daylight, RED).resize(
                    (92, 92), Image.Resampling.NEAREST
                )
                ink = ImageChops.invert(icon.convert("L")).getbbox()
                x = 517 - 92 + ink[0]
                w, h = ink[2] - ink[0], ink[3] - ink[1]
                self.assertEqual(frame.crop((x, 12, x + w, 12 + h)).tobytes(), icon.crop(ink).tobytes())
                for bounds in (
                    (0, 0, 529, 12),
                    (x - 10, 12, x, 12 + h),
                    (517, 12, 528, 12 + h),
                ):
                    self.assertEqual(frame.crop(bounds).getcolors(), [( (bounds[2]-bounds[0])*(bounds[3]-bounds[1]), (255, 255, 255) )])

    def test_rain_icon_spacing(self):
        now = datetime(2026, 12, 24, 1, 20, tzinfo=NY)
        for condition in ("Rain", "Partly cloudy"):
            report = replace(self.forecast(now), condition=condition)
            frame = preview(*separate(render(now, report, None)))
            inv = ImageChops.invert(frame)
            date = inv.crop((0, 0, 175, 42)).getbbox()
            # Split the title + condition column (y=0..78) into its two ink bands.
            col = inv.crop((175, 0, 415, 78))
            bands = []
            start = None
            for y in range(col.height):
                has_ink = col.crop((0, y, col.width, y + 1)).getbbox() is not None
                if has_ink and start is None:
                    start = y
                elif not has_ink and start is not None:
                    bands.append((start, y - 1))
                    start = None
            self.assertEqual(len(bands), 2, condition)
            title = inv.crop((175, bands[0][0], 415, bands[0][1] + 1)).getbbox()
            cond = inv.crop((175, bands[1][0], 415, bands[1][1] + 1)).getbbox()
            icon = inv.crop((420, 0, 520, 100)).getbbox()
            rule = inv.crop((525, 0, 535, 200)).getbbox()
            # Topmost ink pixel aligns across date, title, weather icon, and vertical rule.
            self.assertEqual((date[1], bands[0][0], icon[1], rule[1]), (12, 12, 12, 12), condition)
            self.assertEqual(175 + title[0], 180, condition)
            title_bot = bands[0][1]
            cond_top, cond_bot = bands[1]
            # Condition sits 6 px below title, right-aligned to the title's right edge, above brownstones.
            self.assertEqual(cond_top - title_bot - 1, 6, condition)
            self.assertLess(cond_bot, 78, condition)
            title_right = 175 + title[2] - 1
            cond_right = 175 + cond[2] - 1
            self.assertEqual(cond_right, max(title_right, 180 + 170 - 1), condition)
            if condition == "Rain":
                self.assertEqual(icon[2] - icon[0], 88)

    def test_detail_line_spacing(self):
        now = datetime(2026, 12, 24, 1, 20, tzinfo=NY)
        for condition in ("Rain", "Partly cloudy"):
            report = replace(self.forecast(now), condition=condition)
            frame = preview(*separate(render(now, report, None)))
            inv = ImageChops.invert(frame)
            slices = ((112, 141), (141, 169), (169, 196))
            rows = []
            key_lefts = []
            val_lefts = []
            for y1, y2 in slices:
                kbox = inv.crop((325, y1, 430, y2)).getbbox()
                vbox = inv.crop((430, y1, 526, y2)).getbbox()
                rows.append((y1 + kbox[1], y1 + kbox[3] - 1))
                key_lefts.append(325 + kbox[0])
                val_lefts.append(430 + vbox[0])
            uv, wind, sun = rows
            wind_full = inv.crop((430, slices[1][0], 526, slices[1][1])).getbbox()
            feels = inv.crop((0, 165, 175, 198)).getbbox()
            bldg = inv.crop((175, 72, 325, 198)).getbbox()
            rule = inv.crop((525, 0, 535, 200)).getbbox()
            # Keys and values share exact left ink columns (UV/Wind/Sunrise and 0/10/7).
            self.assertEqual(key_lefts, [332, 332, 332], condition)
            self.assertEqual(val_lefts, [433, 433, 433], condition)
            self.assertEqual(uv, (120, 135), condition)
            self.assertEqual(wind, (147, 162), condition)
            self.assertEqual(slices[1][0] + wind_full[3] - 1, 166, condition)
            self.assertEqual(sun[0], 174, condition)
            self.assertIn(sun[1], (189, 190), condition)
            # 11 px equidistant gaps between UV -> Wind -> Sunrise
            self.assertEqual(wind[0] - uv[1] - 1, 11, condition)
            self.assertEqual(sun[0] - wind[1] - 1, 11, condition)
            self.assertEqual(sun[0] - (slices[1][0] + wind_full[3] - 1) - 1, 7, condition)
            # Bottom-aligned floor across Feels like, brownstones, Sunrise, and vertical rule
            self.assertIn(165 + feels[3] - 1, (189, 190), condition)
            self.assertGreaterEqual(feels[0], 24, condition)
            self.assertEqual(72 + bldg[3] - 1, 189, condition)
            self.assertEqual(rule[3] - 1, 189, condition)

    def test_colors_on_panel(self):
        now = datetime(2026, 12, 22, 19, 50, tzinfo=NY)
        weather = replace(self.forecast(now), condition="Clear", temperature=39, celsius=4)
        planes = separate(render(now, weather, None))
        buffers(*planes)
        frame = preview(*planes)
        red, black = (255, 0, 0), (0, 0, 0)
        self.assertIn(black, {c for _, c in frame.crop((24, 10, 174, 42)).getcolors()})
        title = frame.crop((175, 10, 415, 42))
        self.assertEqual(ImageChops.invert(title).getbbox()[0] + 175, 180)
        for rect in [
            (180, 10, 415, 43),
            (24, 115, 154, 155),
            (180, 46, 415, 74),
            (690, 355, 725, 395),
        ]:
            colors = {c for _, c in frame.crop(rect).getcolors()}
            self.assertIn(red, colors)
            self.assertNotIn(black, colors, rect)
        self.assertNotIn(red, {c for _, c in frame.crop((24, 469, 72, 512)).getcolors()})
        for y in (38, 103, 168):
            self.assertIn(red, {c for _, c in frame.crop((796, y - 11, 806, y + 11)).getcolors()})
        for x, top in ((3, 25), (47, 30), (91, 50)):
            self.assertEqual(frame.getpixel((180 + x + 6, 69 + top + 2)), red)
            self.assertEqual(frame.getpixel((180 + x + 12, 69 + 95)), black)
            self.assertEqual(frame.getpixel((180 + x + 12, 69 + 110)), red)

    def test_thick_staggered_dividers(self):
        now = datetime(2026, 12, 22, 19, 50, tzinfo=NY)
        black, red = separate(render(now, self.forecast(now), None))
        for center in (208, 336):
            strip = (0, center - 5, 880, center + 5)
            self.assertEqual(red.crop(strip).getextrema(), (255, 255))
            dots = ImageChops.invert(black.crop(strip))
            self.assertEqual(dots.crop((0, 4, 880, 6)).getbbox(), None)
            for y, start in ((0, 27), (6, 33)):
                row = dots.crop((0, y, 880, y + 4))
                self.assertEqual(row.getbbox(), (start, 0, start + 68 * 12 + 4, 4))
                self.assertEqual(row.histogram()[255], 69 * 12)


if __name__ == "__main__":
    unittest.main()
