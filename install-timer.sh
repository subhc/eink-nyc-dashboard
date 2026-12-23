#!/bin/sh
# Run this script as the display user. Only the unit installation needs sudo.
set -eu
cd "$(dirname "$0")"
user=$(id -un)
if [ "$user" = root ] || [ "$(pwd -P)" != "/home/$user/eink-nyc-dashboard" ]; then
    echo "Run as the display user from /home/USERNAME/eink-nyc-dashboard" >&2
    exit 1
fi
calendar=$(.venv/bin/python settings.py)
systemd-analyze calendar "$calendar"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/eink-nyc-dashboard@.timer"; rmdir "$tmp"' EXIT
sed "s|@CALENDAR@|$calendar|" systemd/eink-nyc-dashboard@.timer.in > "$tmp/eink-nyc-dashboard@.timer"
systemd-analyze verify --instance="$user" systemd/eink-nyc-dashboard@.service "$tmp/eink-nyc-dashboard@.timer"
sudo install -m 0644 systemd/eink-nyc-dashboard@.service "$tmp/eink-nyc-dashboard@.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable "eink-nyc-dashboard@$user.timer"
sudo systemctl restart "eink-nyc-dashboard@$user.timer"
systemctl list-timers "eink-nyc-dashboard@$user.timer"
