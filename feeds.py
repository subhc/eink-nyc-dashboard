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
PLATFORMS = {TRANSIT["up_stop"]: "Uptown", TRANSIT["down_stop"]: "Downtown"}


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


Arrivals = dict[str, list[int]]


def arrivals(data: bytes, now: float) -> Arrivals:
    """Select the next distinct trains per platform from a fresh GTFS-RT feed."""
    feed = gtfs.FeedMessage.FromString(data)
    if not -60 <= now - feed.header.timestamp <= TRANSIT["max_age_seconds"]:
        raise ValueError("MTA feed timestamp out of range")
    predictions = {stop: {} for stop in PLATFORMS}
    for entity in feed.entity:
        if entity.is_deleted or not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        trip = update.trip
        if trip.route_id != TRANSIT["route"] or trip.schedule_relationship in (
            gtfs.TripDescriptor.CANCELED,
            gtfs.TripDescriptor.DELETED,
        ):
            continue
        for stop in update.stop_time_update:
            if stop.stop_id not in PLATFORMS or stop.schedule_relationship in (
                gtfs.TripUpdate.StopTimeUpdate.SKIPPED,
                gtfs.TripUpdate.StopTimeUpdate.NO_DATA,
            ):
                continue
            eta = stop.arrival.time or stop.departure.time
            # Allow for SPI transfer and the full three-colour refresh.
            if now + TRANSIT["min_arrival_seconds"] <= eta <= now + TRANSIT["horizon_minutes"] * 60:
                predictions[stop.stop_id][trip.trip_id or entity.id] = eta
    return {
        direction: sorted(predictions[stop].values())[: TRANSIT["arrivals"]]
        for stop, direction in PLATFORMS.items()
    }


def fetch_trains() -> Arrivals | None:
    for attempt in range(NETWORK["transit_attempts"]):
        try:
            response = requests.get(MTA, timeout=TIMEOUT)
            response.raise_for_status()
            return arrivals(response.content, time.time())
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
