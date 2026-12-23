import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from PIL import Image, ImageChops

from feeds import arrivals, gtfs, parse_apple
from panel import buffers
from screen import SIZE, next_refresh, preview, render, separate
from settings import ZONE as NY


class DashboardTest(unittest.TestCase):
    @patch("feeds.PLATFORMS", {"132N": "Uptown", "132S": "Downtown"})
    def test_future_ones_by_platform(self):
        now = 1800000000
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
        self.assertEqual(
            arrivals(data, now),
            {
                "Uptown": [now + 100, now + 122, now + 222],
                "Downtown": [now + 56, now + 76, now + 135],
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

    def test_next_refresh(self):
        for start, expected in [
            ((2026, 12, 22, 10, 4, 29), "22 10:05 AM"),
            ((2026, 12, 22, 10, 4, 30), "22 10:10 AM"),
            ((2026, 12, 22, 10, 5, 5), "22 10:10 AM"),
            ((2026, 12, 22, 23, 58, 0), "23 12:00 AM"),
            ((2026, 3, 8, 1, 59, 0), "08 03:00 AM"),
            ((2026, 11, 1, 1, 59, 0), "01 01:00 AM"),
        ]:
            self.assertEqual(
                next_refresh(datetime(*start, tzinfo=NY)).strftime("%d %I:%M %p"), expected
            )

    def test_clock_and_arrival_columns_are_independent(self):
        now = datetime(2026, 12, 22, 23, 58, tzinfo=NY)
        etas = [int(now.timestamp()) + t for t in (90, 315, 600)]
        trains = {"Uptown": etas, "Downtown": etas[1:]}

        def lower_panel(when, rows):
            return preview(*separate(render(when, None, rows))).crop((0, 340, 880, 528))

        original = lower_panel(now, trains)
        later = lower_panel(now + timedelta(minutes=5), trains)
        changes = ImageChops.difference(original, later).getbbox()
        self.assertIsNotNone(changes)
        self.assertLess(changes[2], 280)
        for direction, upper_row in (("Uptown", True), ("Downtown", False)):
            missing = lower_panel(now, {**trains, direction: []})
            changes = ImageChops.difference(original, missing).getbbox()
            self.assertGreater(changes[0], 350)
            if upper_row:
                self.assertLess(changes[3], 126)
            else:
                self.assertGreater(changes[1], 126)

    def test_weather_and_screen(self):
        now = datetime(2026, 12, 22, 23, 57, tzinfo=NY)
        weather = self.forecast(now)
        self.assertEqual((weather.temperature, weather.feels, weather.wind), (32, 23, 10))
        self.assertEqual(weather.celsius, 0)
        self.assertEqual(weather.condition, "Partly cloudy")
        etas = [int(now.timestamp()) + t for t in (70, 240, 510)]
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
        for condition in ("Clear", "Mostly clear", "Partly cloudy", "Cloudy", "Rain"):
            for daylight in (True, False):
                report = replace(self.forecast(now), condition=condition, daylight=daylight)
                frame = render(now, report, None)
                icon = weather_mark(condition, daylight, RED).resize(
                    (72, 72), Image.Resampling.NEAREST
                )
                self.assertEqual(frame.crop((248, 5, 320, 77)).tobytes(), icon.tobytes())
                for bounds in (
                    (239, 5, 248, 77),
                    (248, 77, 320, 82),
                    (320, 5, 329, 77),
                    (458, 58, 503, 115),
                ):
                    self.assertEqual(frame.crop(bounds).getcolors()[0][1], (255, 255, 255))
                    self.assertEqual(len(frame.crop(bounds).getcolors()), 1)

    def test_colors_on_panel(self):
        now = datetime(2026, 12, 22, 19, 50, tzinfo=NY)
        weather = replace(self.forecast(now), condition="Clear", temperature=39, celsius=4)
        planes = separate(render(now, weather, None))
        buffers(*planes)
        frame = preview(*planes)
        red, black = (255, 0, 0), (0, 0, 0)
        for rect in [
            (24, 10, 247, 57),
            (24, 120, 154, 160),
            (174, 80, 354, 113),
            (303, 415, 350, 459),
        ]:
            colors = {c for _, c in frame.crop(rect).getcolors()}
            self.assertIn(red, colors)
            self.assertNotIn(black, colors, rect)
        self.assertEqual(frame.getpixel((329, 493)), black)
        self.assertNotIn(red, {c for _, c in frame.crop((303, 471, 350, 514)).getcolors()})
        for y in (45, 104, 163):
            self.assertIn(red, {c for _, c in frame.crop((796, y - 11, 806, y + 11)).getcolors()})
        for x, top in ((3, 25), (47, 30), (91, 50)):
            self.assertEqual(frame.getpixel((364 + x + 6, 65 + top + 2)), red)
            self.assertEqual(frame.getpixel((364 + x + 12, 65 + 95)), black)
            self.assertEqual(frame.getpixel((364 + x + 12, 65 + 110)), red)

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
