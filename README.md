# E-Ink NYC Dashboard

**Will it snow before your train arrives?** A Raspberry Pi draws the forecast over a row of brownstones and shows the next three arrivals in each direction on the 1 line at 14 St.

![Christmas morning on 14th Street. Light snow, 29°F, and uptown and downtown 1 train arrivals on a three-color e-paper display.](docs/christmas.png)

*Christmas morning · 880 × 528 pixels · Screenshot from the renderer with illustrative December 25 readings. The application requests live data on every run.*

[First preview](#first-preview) · [WeatherKit](#add-weatherkit) · [Configure](#configure-the-dashboard) · [Install on a Pi](#install-on-a-pi) · [Troubleshooting](#troubleshooting)

The default location is the 14 St station at Seventh Avenue. Keep personal coordinates and stops in the ignored `config.local.toml`.

The red arrow points uptown and the black arrow points downtown. Each time is a predicted arrival, so you can compare it with your watch even between refreshes. **Next update** estimates when the next screen will be ready. A refresh starts 30 seconds before each five-minute boundary and typically finishes a few seconds past it.

## First preview

Use Python 3.11 or newer on macOS or Linux. You can start with just a network connection. The first run shows live subway arrivals, with an unavailable message in the weather area until you configure WeatherKit. The bundled Nunito Sans font keeps the layout consistent across machines.

```sh
cd ~
git clone https://github.com/subhc/eink-nyc-dashboard.git
cd eink-nyc-dashboard
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest
.venv/bin/python dashboard.py
```

Open **`preview.png`** in the checkout. On macOS, run `open preview.png`. The default command leaves the display alone. Only `--display` initializes GPIO and SPI. If you are starting on a Pi, use the [Pi setup](#install-on-a-pi) below to include its system GPIO libraries.

## Add WeatherKit

1. Register a WeatherKit-enabled Services ID and key in your [Apple Developer account](https://developer.apple.com/help/account/capabilities/create-a-services-identifier-and-private-key-for-weatherkit/). Note your Team ID, Key ID and Services ID.
2. Keep the downloaded `.p8` file outside the checkout. Run the following from the project directory on the machine that will fetch weather. Replace all four placeholders.

```sh
.venv/bin/python install_key.py YOUR_TEAM_ID YOUR_KEY_ID com.example.weather \
  < /private/path/to/AuthKey.p8
```

The installer checks the key against the live API before writing anything permanent. It stores the key and `weatherkit.env` under `~/.config/eink-nyc-dashboard/`. The [example environment file](weatherkit.env.example) shows the four variable names and contains placeholders only. The systemd service reads the private file automatically.

For a terminal preview, load the file created by the installer in a subshell.

```sh
(
  set -a
  . "$HOME/.config/eink-nyc-dashboard/weatherkit.env"
  set +a
  .venv/bin/python dashboard.py
)
```

## Configure the dashboard

[config.toml](config.toml) holds the shipped defaults. Put your changes in `config.local.toml` beside it. A local value replaces only its matching key, and Git ignores the local file. The Pi reads both files at the start of each run.

```sh
cp -n config.local.toml.example config.local.toml
nano config.local.toml
.venv/bin/python settings.py
```

**Choose the two names independently.** Set `location.name` for the red title (1–16 characters) and `transit.station` for the station heading (1–32 characters). Spaces count. Use a single line with no leading or trailing spaces. The renderer reduces the font size for wide names and adds an ellipsis if necessary. Changing the title alone keeps your coordinates and stop IDs unchanged.

The last command validates the settings and prints the systemd calendar. For example, this configuration keeps the 14th Street station, switches the forecast to Celsius and uses a smaller weather icon.

```toml
[location]
name = "14th Street"
latitude = 40.737826
longitude = -74.000201
timezone = "America/New_York"
country = "US"

[transit]
route = "1"
station = "14 St"
up_stop = "132N"
down_stop = "132S"

[weather]
primary_unit = "C"
wind_unit = "km/h"

[layout]
icon_size = 60
clock_24h = true
up_arrow = "red"
down_arrow = "black"

[schedule]
minutes = 5
lead_seconds = 30
```

| To change | Edit |
| --- | --- |
| Neighborhood | Set the name, decimal coordinates, IANA time zone and country. The weather location and subway stops are independent. |
| Station or line | Use the [MTA feeds and static GTFS](https://www.mta.info/developers) to match the route, feed URL and two platform IDs. The upper row uses `up_stop`. A new station label alone leaves the predictions unchanged. |
| Train selection | Set `arrivals` from 1 to 3. `min_arrival_seconds` hides trains likely to depart while the panel refreshes. `max_age_seconds` rejects stale feeds. |
| Forecast | Choose up to 8 hours and 3 days. Set `show_chance_from` to the minimum hourly precipitation percentage to print. Use `enabled = false` in `[weather]` to skip weather requests. |
| Artwork | Adjust `icon_x`, `icon_y`, `icon_size` and `show_brownstones`. The 72 px header icon is independent of the smaller forecast icons. Preview changes before refreshing the panel. |
| Timing | Choose a minute interval of 3 or more that divides 60 evenly. Lead time is 0–59 seconds. **Rerun `./install-timer.sh` after changing either value.** |
| Network and hardware | Adjust request timeouts and retries in `[network]`. Set the driver folder and BUSY timeout in `[panel]`. The controller commands and geometry target one specific panel. |

## Install on a Pi

The tested hardware is a **Raspberry Pi Zero 2 W** running Raspberry Pi OS Trixie and a **HINK-E075A07-A0** 7.5-inch black, white and red panel with an SSD1677-compatible driver board. Check the panel code and connector orientation before connecting it. The 800 × 480 model uses a different driver. Connect the raw panel through its compatible controller board with the Pi powered off.

### 1. Enable SPI and install dependencies

The service expects a regular account with home directory `/home/USERNAME` and access to SPI and GPIO. Run the commands as that user. Enable SPI in **raspi-config → Interface Options → SPI** and reboot if prompted.

```sh
sudo raspi-config
sudo apt update
sudo apt install git python3-venv python3-pil python3-requests python3-jwt \
  python3-cryptography python3-gpiozero python3-lgpio python3-spidev
ls /dev/spidev0.0
```

The driver uses SPI0 CE0 at 4 MHz. BCM pins are MOSI 10, SCLK 11, CS 8, DC 25, RST 17, BUSY 24 and power control 18. Check your adapter's documentation for its power connector.

### 2. Install the dashboard and driver

For a fresh install, keep the two checkouts side by side. Skip either clone if you already have that checkout. The driver revision below is the one tested on the Pi.

```sh
cd ~
git clone https://github.com/subhc/eink-nyc-dashboard.git
git clone https://github.com/waveshareteam/e-Paper.git
git -C e-Paper checkout 595d50b2cd37cd5770afc11e7d73794fed77785d
cd eink-nyc-dashboard
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest
.venv/bin/python dashboard.py
```

If the Waveshare library is elsewhere, set `[panel].driver_path` in your local TOML to the directory containing `waveshare_epd`. Paths are relative to the dashboard checkout or absolute. Follow [Add WeatherKit](#add-weatherkit) on the Pi and inspect the preview before enabling the timer.

### 3. Start the display

Stop any other service driving the same panel first. The installer validates the timer, installs two systemd templates and enables the timer for your account. The first automatic refresh starts at the next scheduled time.

```sh
cd ~/eink-nyc-dashboard
./install-timer.sh
systemctl list-timers "eink-nyc-dashboard@$USER.timer"
journalctl -u "eink-nyc-dashboard@$USER.service" -n 20 --no-pager
```

A successful cycle logs the feed status, gate range, BUSY duration and sleep state. The saved `last-display.png` shows the pixel data sent to the panel. Check the physical screen for alignment and ghosting. The one-shot service is normally inactive between runs.

To pause automatic updates, run `sudo systemctl disable --now "eink-nyc-dashboard@$USER.timer"`. Let any active refresh finish before disconnecting hardware. To resume, run `./install-timer.sh`.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Weather unavailable | Confirm the key was installed for the same user as the service. Check the Pi clock and WeatherKit access. Terminal previews need the environment loaded in that shell. |
| Estimates unavailable | Check the feed URL, network and system clock. Stale responses are discarded. “No arrivals listed” means the feed was readable but no train matched the filters. |
| No display change | Inspect the service log, verify `/dev/spidev0.0`, check the driver path and confirm that only one service owns the display. |
| Next update looks wrong | Run `.venv/bin/python settings.py` and compare its output with the timer. Reinstall after schedule edits. The timer runs in UTC and the clock displays the chosen local zone. |
| Screen flashes while updating | This panel uses a full three-color refresh. The BUSY signal typically lasts about 28 seconds. Allow roughly 35 seconds for the entire cycle. |

## How it works

- [feeds.py](feeds.py) validates WeatherKit and GTFS Realtime data independently. If one feed fails, the other can still render.
- [screen.py](screen.py) and [symbols.py](symbols.py) draw the layout, brownstones and weather symbols. The preview is reconstructed from the same two one-bit planes sent to the panel.
- [panel.py](panel.py) uses Waveshare's SPI and GPIO helpers with the [SSD1677 three-color settings](https://github.com/esphome/esphome/blob/155607fed6db470349d7b70313be2638811746fa/esphome/components/epaper_spi/models/ssd1677_bwr.py). The visible rows occupy gates 152–679. The controller sleeps between updates.
- [dashboard.py](dashboard.py) runs one cycle. [settings.py](settings.py) validates device overrides and generates the schedule consumed by the installer.

## Data and credits

Transit predictions come from [MTA Open Data](https://www.mta.info/developers). This is an independent project. [Nunito Sans](fonts/OFL.txt) is included under the SIL Open Font License.

Live weather comes from [Apple Weather](https://developer.apple.com/weatherkit/data-source-attribution/). The current panel layout omits the Apple Weather attribution mark. Review [Apple’s attribution requirements](https://developer.apple.com/weatherkit/#attribution-requirements) and provide the required attribution before publicly displaying live WeatherKit data. The Christmas screenshot uses illustrative readings.
