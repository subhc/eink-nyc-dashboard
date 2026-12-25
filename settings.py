"""Load and validate public defaults plus optional per-device overrides."""

import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent


def load_settings(override: Path = ROOT / "config.local.toml") -> dict:
    with (ROOT / "config.toml").open("rb") as file:
        config = tomllib.load(file)
    if override.exists():
        with override.open("rb") as file:
            changes = tomllib.load(file)
        for section, values in changes.items():
            if section not in config or not isinstance(values, dict):
                raise ValueError(f"Unknown configuration section [{section}]")
            for key, value in values.items():
                default = config[section].get(key)
                if type(value) is not type(default) and not (
                    isinstance(default, float) and type(value) is int
                ):
                    raise ValueError(f"Unknown setting or incorrect type for {section}.{key}")
                config[section][key] = value
    validate(config)
    return config


def validate(config: dict) -> None:
    place, transit, weather = config["location"], config["transit"], config["weather"]
    layout, schedule = config["layout"], config["schedule"]
    ZoneInfo(place["timezone"])
    for field, value, limit in (
        ("location.name", place["name"], 16),
        ("transit.station", transit["station"], 32),
    ):
        if not 1 <= len(value) <= limit or value != value.strip() or not value.isprintable():
            raise ValueError(f"{field} must be 1–{limit} printable characters without outer spaces")
    if not (-90 <= place["latitude"] <= 90 and -180 <= place["longitude"] <= 180):
        raise ValueError("Invalid coordinates")
    if transit["direction"] not in ("Uptown", "Downtown"):
        raise ValueError("Direction must be Uptown or Downtown")
    if not all(
        isinstance(r, str) and 1 <= len(r) <= 3 and r == r.strip() and r.isprintable()
        for r in [transit["route"], *transit["extra_routes"]]
    ):
        raise ValueError("Transit routes must be 1–3 printable characters without outer spaces")
    if not 1 <= weather["forecast_hours"] <= 8 or not 1 <= weather["forecast_days"] <= 3:
        raise ValueError("The panel fits 1–8 hours and 1–3 days")
    if weather["primary_unit"] not in ("C", "F") or weather["wind_unit"] not in ("mph", "km/h"):
        raise ValueError("Use C or F and mph or km/h")
    if not 0 <= weather["show_chance_from"] <= 100:
        raise ValueError("Precipitation threshold must be a percentage")
    if (
        schedule["minutes"] < 3
        or 60 % schedule["minutes"]
        or not 0 <= schedule["lead_seconds"] < 60
    ):
        raise ValueError("Use a divisor of 60 from 3 to 60 minutes and 0–59 seconds of lead time")
    if any(layout[k] not in ("black", "red") for k in ("up_arrow", "down_arrow", "route_color")):
        raise ValueError("Accent colors must be black or red")
    if not 10 <= layout["chance_size"] <= 22:
        raise ValueError("Precipitation percentages must be 10–22 px")
    size = layout["icon_size"]
    if not (
        16 <= size <= 108
        and 0 <= layout["icon_y"] <= 118 - size
        and 400 <= layout["icon_x"] <= 517 - size
    ):
        raise ValueError("Keep the header icon within x=400–517 and y=0–118")
    if not (
        72 <= layout["rain_icon_size"] <= 108
        and 0 <= layout["rain_icon_y"] <= 118 - layout["rain_icon_size"]
        and 0 <= layout["rain_gap"] <= 10
    ):
        raise ValueError("Check rain icon size, vertical offset and gap")
    if not 10 <= layout["minimum_font_size"] <= 22:
        raise ValueError("Use a minimum font size from 10 to 22")
    if any(not 1 <= layout[k] <= 254 for k in ("black_threshold", "red_threshold")):
        raise ValueError("Ink thresholds must be between 1 and 254")
    if min(config["network"].values()) <= 0 or config["panel"]["busy_timeout_seconds"] <= 0:
        raise ValueError("Network and panel timeouts and retry counts must be positive")
    if not (ROOT / layout["font"]).is_file():
        raise ValueError("Cannot find configured font")


def calendar(schedule: dict) -> str:
    """Start one lead interval before each aligned wall-clock boundary."""
    minutes, lead = schedule["minutes"], schedule["lead_seconds"]
    first = minutes - 1 if lead else 0
    minute = f"{first:02}" if minutes == 60 else f"{first:02}/{minutes}"
    return f"*-*-* *:{minute}:{(-lead) % 60:02} UTC"


CONFIG = load_settings()
ZONE = ZoneInfo(CONFIG["location"]["timezone"])
if __name__ == "__main__":
    print(calendar(CONFIG["schedule"]))
