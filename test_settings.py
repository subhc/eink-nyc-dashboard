"""Offline configuration checks for display and timer boundaries."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from feeds import WEATHER, forecast_temperature
from screen import LAYOUT, clock
from settings import calendar, load_settings


class SettingsTest(unittest.TestCase):
    def test_device_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            file.write_text('[layout]\nicon_size = 48\n[transit]\nextra_routes = ["2"]\n')
            config = load_settings(file)
            self.assertEqual(config["layout"]["icon_size"], 48)
            self.assertEqual(config["layout"]["icon_x"], 425)
            self.assertEqual(config["transit"]["extra_routes"], ["2"])
            for invalid in ("unknown = 1", "icon_size = 120", "icon_size = true"):
                with self.assertRaises(ValueError):
                    file.write_text("[layout]\n" + invalid)
                    load_settings(file)

    def test_custom_names(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "local.toml"
            for section, key, limit in (("location", "name", 16), ("transit", "station", 32)):
                file.write_text(f'[{section}]\n{key} = "{"W" * limit}"')
                self.assertEqual(len(load_settings(file)[section][key]), limit)
                for invalid in ("", " ", " left", "right ", "W" * (limit + 1), "two\\nlines"):
                    file.write_text(f'[{section}]\n{key} = "{invalid}"')
                    with self.assertRaisesRegex(ValueError, key):
                        load_settings(file)

    def test_calendar(self):
        self.assertEqual(calendar({"minutes": 60, "lead_seconds": 30}), "*-*-* *:59:30 UTC")
        schedule = {"minutes": 10, "lead_seconds": 20}
        self.assertEqual(calendar(schedule), "*-*-* *:09/10:40 UTC")
        schedule["lead_seconds"] = 0
        self.assertEqual(calendar(schedule), "*-*-* *:00/10:00 UTC")

    def test_metric_and_24_hour_display(self):
        with patch.dict(WEATHER, primary_unit="C"), patch.dict(LAYOUT, clock_24h=True):
            self.assertEqual(forecast_temperature(3.1), 3)
            self.assertEqual(clock(datetime(2026, 12, 25, 21, 0)), "21:00")
