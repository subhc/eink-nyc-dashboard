"""Validate a WeatherKit key from stdin before saving it outside the checkout."""

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

from feeds import weatherkit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("team")
    parser.add_argument("key_id")
    parser.add_argument("service")
    args = parser.parse_args()
    team, key_id, service = args.team, args.key_id, args.service
    if not all(re.fullmatch(r"[A-Za-z0-9]+", value) for value in (team, key_id)):
        parser.error("Expected alphanumeric Team ID and Key ID")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", service):
        parser.error("Expected a Services ID such as com.example.weather")
    os.umask(0o077)
    folder = Path.home() / ".config" / "eink-nyc-dashboard"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.stat().st_mode & 0o077 or folder.is_symlink():
        sys.exit("Expected a private configuration directory")
    config = {
        "WEATHERKIT_TEAM_ID": team,
        "WEATHERKIT_KEY_ID": key_id,
        "WEATHERKIT_SERVICE_ID": service,
    }
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        incoming = Path(tmp) / "key.p8"
        incoming.write_bytes(sys.stdin.buffer.read(16384))
        os.environ.update(config, WEATHERKIT_KEY_PATH=str(incoming))
        try:
            weatherkit()
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            sys.exit(
                f"WeatherKit test failed ({type(exc).__name__}, status {status}). "
                "The active configuration was left unchanged."
            )
        destination = folder / f"AuthKey_{key_id}.p8"
        if destination.exists() and destination.read_bytes() != incoming.read_bytes():
            sys.exit("A different key already exists under that Key ID")
        config["WEATHERKIT_KEY_PATH"] = str(destination)
        env = Path(tmp) / "weatherkit.env"
        env.write_text("".join(f"{k}={v}\n" for k, v in config.items()))
        incoming.replace(destination)
        env.replace(folder / "weatherkit.env")
    print("WeatherKit verified and configured for the next scheduled refresh.")


if __name__ == "__main__":
    main()
