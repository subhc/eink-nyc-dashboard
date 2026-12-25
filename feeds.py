"""WeatherKit observations, forecasts and GTFS Realtime arrivals."""

import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import jwt
import requests
from google.transit import gtfs_realtime_pb2 as gtfs

import timetable
from settings import CONFIG, ZONE

PLACE = CONFIG["location"]
TRANSIT = CONFIG["transit"]
WEATHER = CONFIG["weather"]
NETWORK = CONFIG["network"]
MTA = TRANSIT["feed"]
WEATHERKIT = (
    f"https://weatherkit.apple.com/api/v1/weather/en/{PLACE['latitude']}/{PLACE['longitude']}"
)
TIMEOUT = (NETWORK["connect_seconds"], NETWORK["read_seconds"])
LOG = logging.getLogger(__name__)
DIRECTION = TRANSIT["direction"]
PLATFORM = TRANSIT["up_stop" if DIRECTION == "Uptown" else "down_stop"]


@dataclass(frozen=True)
class Hour:
    start: datetime
    temperature: int
    condition: str
    daylight: bool
    chance: int


@dataclass(frozen=True)
class Day:
    date: date
    high: int
    low: int
    condition: str
    chance: int


@dataclass(frozen=True)
class Weather:
    observed: int
    temperature: int
    celsius: int
    feels: int
    wind: int
    condition: str
    daylight: bool
    hours: tuple[Hour, ...]
    days: tuple[Day, ...]
    next_sun: tuple[str, datetime] | None
    uv_index: int | None = None


@dataclass(frozen=True, order=True)
class Arrival:
    timestamp: int
    scheduled: bool = False
    route: str = TRANSIT["route"]


Arrivals = dict[str, list[Arrival]]


def configured_routes() -> list[str]:
    return list(dict.fromkeys([TRANSIT["route"], *TRANSIT["extra_routes"]]))


def hour_window(now: float) -> tuple[int, int]:
    """Use the clock hour that will be visible after the panel finishes."""
    target = datetime.fromtimestamp(now + CONFIG["schedule"]["lead_seconds"], ZONE)
    start = int(target.replace(minute=0, second=0, microsecond=0).timestamp())
    return start, start + 3600


def arrivals(data: bytes, now: float, schedule=None) -> Arrivals:
    """Collect one direction for a fixed hour, inclusive of its start only."""
    feed = gtfs.FeedMessage.FromString(data)
    if not -60 <= now - feed.header.timestamp <= TRANSIT["max_age_seconds"]:
        raise ValueError("MTA feed timestamp out of range")
    routes = configured_routes()
    allowed = set(routes)
    predictions = {r: {} for r in routes}
    known = {r: set() for r in routes}
    start, end = hour_window(now)
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        trip = update.trip
        if trip.route_id not in allowed:
            continue
        if trip.schedule_relationship in (
            gtfs.TripDescriptor.CANCELED,
            gtfs.TripDescriptor.DELETED,
        ):
            known[trip.route_id].add(trip.trip_id)
            continue
        for stop in update.stop_time_update:
            if stop.stop_id != PLATFORM:
                continue
            known[trip.route_id].add(trip.trip_id)
            if stop.schedule_relationship in (
                gtfs.TripUpdate.StopTimeUpdate.SKIPPED,
                gtfs.TripUpdate.StopTimeUpdate.NO_DATA,
            ):
                continue
            eta = stop.arrival.time or stop.departure.time
            if start <= eta < end:
                predictions[trip.route_id][trip.trip_id or entity.id] = eta
    times = []
    for route_id in routes:
        live = predictions[route_id]
        if not live:
            continue
        times.extend(Arrival(t, route=route_id) for t in live.values())
        if schedule:
            # Fill each active route's tail and any elapsed part of the hour independently.
            last_live = max(live.values())
            for stop, eta in timetable.scheduled(
                schedule, start, end, known[route_id], route=route_id
            ):
                if stop == PLATFORM and (eta > last_live or eta < now):
                    times.append(Arrival(eta, scheduled=True, route=route_id))
    return {DIRECTION: sorted(times)}


def fetch_trains() -> Arrivals | None:
    schedule = None
    if TRANSIT["timetable_url"]:
        try:
            schedule = timetable.load()
        except Exception as exc:
            LOG.warning(
                "Published schedule unavailable (%s), using live arrivals", type(exc).__name__
            )
    for attempt in range(NETWORK["transit_attempts"]):
        try:
            response = requests.get(MTA, timeout=TIMEOUT)
            response.raise_for_status()
            return arrivals(response.content, time.time(), schedule)
        except Exception as exc:
            LOG.warning("MTA request failed (%s): %s", type(exc).__name__, exc)
            if attempt + 1 < NETWORK["transit_attempts"]:
                time.sleep(NETWORK["retry_seconds"])
    return None


def fahrenheit(celsius):
    return round(celsius * 1.8 + 32)


def forecast_temperature(celsius: float) -> int:
    return fahrenheit(celsius) if WEATHER["primary_unit"] == "F" else round(celsius)


def local(iso):
    return datetime.fromisoformat(iso).astimezone(ZONE)


def condition(item):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", item["conditionCode"]).capitalize()


def chance(item):
    return round(100 * (item.get("precipitationChance") or 0))


def parse_apple(payload: dict, now: float) -> Weather:
    current = payload["currentWeather"]
    today = datetime.fromtimestamp(now, ZONE).date()
    # Select real hourly boundaries by epoch so the repeated fall hour survives.
    upcoming = {}
    for item in payload.get("forecastHourly", {}).get("hours", []):
        start = local(item["forecastStart"])
        stamp = start.timestamp()
        if now < stamp <= now + WEATHER["forecast_hours"] * 3600:
            upcoming[stamp] = Hour(
                start,
                forecast_temperature(item["temperature"]),
                condition(item),
                item["daylight"],
                chance(item),
            )

    outlook = {}
    solar = {}
    for item in payload.get("forecastDaily", {}).get("days", []):
        day = local(item["forecastStart"]).date()
        if today < day <= today + timedelta(days=WEATHER["forecast_days"]):
            outlook[day] = Day(
                day,
                forecast_temperature(item["temperatureMax"]),
                forecast_temperature(item["temperatureMin"]),
                condition(item),
                chance(item),
            )
        for event in ("sunrise", "sunset"):
            if item.get(event):
                when = local(item[event])
                if when.timestamp() > now:
                    solar[when.timestamp()] = (event.capitalize(), when)

    return Weather(
        int(local(current["asOf"]).timestamp()),
        fahrenheit(current["temperature"]),
        round(current["temperature"]),
        forecast_temperature(current["temperatureApparent"]),
        round(current["windSpeed"] / (1.609344 if WEATHER["wind_unit"] == "mph" else 1)),
        condition(current),
        current["daylight"],
        tuple(upcoming[k] for k in sorted(upcoming)),
        tuple(outlook[k] for k in sorted(outlook)),
        solar[min(solar)] if solar else None,
        uv_index=current.get("uvIndex"),
    )


def weatherkit() -> Weather:
    team = os.environ["WEATHERKIT_TEAM_ID"]
    service = os.environ["WEATHERKIT_SERVICE_ID"]
    key = Path(os.environ["WEATHERKIT_KEY_PATH"])
    now = int(time.time())
    token = jwt.encode(
        {"iss": team, "sub": service, "iat": now, "exp": now + 600},
        key.read_bytes(),
        algorithm="ES256",
        headers={"kid": os.environ["WEATHERKIT_KEY_ID"], "id": f"{team}.{service}"},
    )
    response = requests.get(
        WEATHERKIT,
        params={
            "dataSets": "currentWeather,forecastHourly,forecastDaily",
            "timezone": ZONE.key,
            "country": PLACE["country"],
        },
        headers={"Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return parse_apple(response.json(), time.time())


def fetch_weather() -> Weather | None:
    if not WEATHER["enabled"]:
        return None
    if not os.environ.get("WEATHERKIT_TEAM_ID"):
        LOG.info("WeatherKit is not configured. Continuing with subway arrivals only.")
        return None
    try:
        report = weatherkit()
        if not -900 <= time.time() - report.observed <= WEATHER["max_age_minutes"] * 60:
            raise ValueError("Weather observation timestamp out of range")
        return report
    except Exception as exc:
        LOG.warning("Weather unavailable (%s): %s", type(exc).__name__, exc)
        return None
