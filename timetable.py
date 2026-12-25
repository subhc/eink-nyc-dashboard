"""Use published MTA stop times beyond the end of the real-time feed."""

import csv
import io
import json
import logging
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import requests

from settings import CONFIG

NY = ZoneInfo("America/New_York")
LOG = logging.getLogger(__name__)
CACHE = Path.home() / ".cache" / "eink-nyc-dashboard" / "timetable.json"


def rows(archive, name):
    with archive.open(f"{name}.txt") as data:
        yield from csv.DictReader(io.TextIOWrapper(data, encoding="utf-8-sig"))


def extract(archive, routes, stops):
    allowed = {routes} if isinstance(routes, str) else set(routes)
    trips = {
        row["trip_id"]: (row["service_id"], row["route_id"])
        for row in rows(archive, "trips")
        if row["route_id"] in allowed
    }
    times = []
    for row in rows(archive, "stop_times"):
        trip = row["trip_id"]
        if row["stop_id"] not in stops or trip not in trips:
            continue
        stamp = row["arrival_time"] or row["departure_time"]
        if stamp:
            h, m, s = map(int, stamp.split(":"))
            service, route_id = trips[trip]
            times.append(
                (service, row["stop_id"], h * 3600 + m * 60 + s, trip.split("_", 1)[-1], route_id)
            )
    return dict(
        times=times,
        calendar=list(rows(archive, "calendar")),
        exceptions=list(rows(archive, "calendar_dates")),
    )


def load():
    """Cache only the configured platforms, refreshing the schedule once a day."""
    transit = CONFIG["transit"]
    routes = list(dict.fromkeys([transit["route"], *transit["extra_routes"]]))
    key = [transit["timetable_url"], routes, transit["up_stop"], transit["down_stop"]]
    saved = None
    if CACHE.exists():
        try:
            candidate = json.loads(CACHE.read_text())
            if candidate["key"] == key:
                saved = candidate["data"]
                if time.time() - CACHE.stat().st_mtime < 86400:
                    return saved
        except (ValueError, OSError, KeyError):
            LOG.warning("Rebuilding timetable cache")
    try:
        response = requests.get(key[0], timeout=(5, 15))
        response.raise_for_status()
        with ZipFile(io.BytesIO(response.content)) as archive:
            data = extract(archive, routes, key[2:])
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=CACHE.parent, mode="w", delete=False) as tmp:
            json.dump(dict(key=key, data=data), tmp)
        Path(tmp.name).replace(CACHE)
        return data
    except Exception:
        if saved is None:
            raise
        LOG.warning("Using cached timetable after download failure")
        return saved


def active_services(data, day: date):
    stamp = day.strftime("%Y%m%d")
    weekday = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[
        day.weekday()
    ]
    active = {
        r["service_id"]
        for r in data["calendar"]
        if r["start_date"] <= stamp <= r["end_date"] and r[weekday] == "1"
    }
    for row in data["exceptions"]:
        if row["date"] == stamp:
            if row["exception_type"] == "1":
                active.add(row["service_id"])
            else:
                active.discard(row["service_id"])
    return active


def scheduled(data, start, end, known, route=None):
    """GTFS days start twelve hours before noon and can run past 24:00."""
    default_route = CONFIG["transit"]["route"]
    day = datetime.fromtimestamp(start, NY).date() - timedelta(days=1)
    while day <= datetime.fromtimestamp(end, NY).date():
        active = active_services(data, day)
        epoch = int(datetime(day.year, day.month, day.day, 12, tzinfo=NY).timestamp()) - 43200
        for item in data["times"]:
            if len(item) == 5:
                service, stop, seconds, trip, row_route = item
            else:
                service, stop, seconds, trip = item
                row_route = default_route
            if route is not None and row_route != route:
                continue
            eta = epoch + seconds
            if service in active and start <= eta < end and trip not in known:
                yield stop, eta
        day += timedelta(days=1)
