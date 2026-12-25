#!/usr/bin/env python3
"""Render a preview by default. Only --display can access the SPI panel."""

import argparse
import logging
from datetime import datetime
from pathlib import Path

from feeds import fetch_trains, fetch_weather
from panel import refresh
from screen import preview, render, separate
from settings import CONFIG, ZONE

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--display", action="store_true", help="write to the connected HINK display"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    weather = fetch_weather()
    trains = fetch_trains()
    now = datetime.now(ZONE)
    if weather:
        LOG.info(
            "WeatherKit %s°F %s, %d hours, %d days",
            weather.temperature,
            weather.condition,
            len(weather.hours),
            len(weather.days),
        )
    if trains is not None:
        routes = "/".join(
            dict.fromkeys([CONFIG["transit"]["route"], *CONFIG["transit"]["extra_routes"]])
        )
        for direction, predictions in trains.items():
            LOG.info(
                "%s %s predictions %s",
                direction,
                routes,
                [
                    f"{t.route}:"
                    + datetime.fromtimestamp(t.timestamp, ZONE).strftime("%H:%M:%S")
                    + ("*" if t.scheduled else "")
                    for t in predictions
                ],
            )
    black, red = separate(render(now, weather, trains))
    frame = preview(black, red)
    if args.display:
        refresh(black, red)
        output = ROOT / "last-display.png"
    else:
        output = ROOT / "preview.png"
    frame.save(output.with_suffix(".tmp"), format="PNG")
    output.with_suffix(".tmp").replace(output)
    LOG.info("Saved %s", output)


if __name__ == "__main__":
    main()
