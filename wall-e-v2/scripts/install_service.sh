#!/bin/bash
# sudo bash scripts/install_service.sh   -> WALL-E starts at every power-on (dormant, sends the Telegram "online" message)
# Remove again:  sudo systemctl disable --now wall-e && sudo rm /etc/systemd/system/wall-e.service
set -e
[ "$EUID" -eq 0 ] || { echo "Run with sudo"; exit 1; }
DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="${SUDO_USER:-pi}"
PY="$DIR/venv/bin/python3"; [ -x "$PY" ] || PY="$(command -v python3)"
sed -e "s|__USER__|$USER_NAME|g" -e "s|__DIR__|$DIR|g" -e "s|__UID__|$(id -u "$USER_NAME")|g" -e "s|__PYTHON__|$PY|g" \
    "$DIR/scripts/wall-e.service" > /etc/systemd/system/wall-e.service
systemctl daemon-reload
systemctl enable wall-e
echo "Installed. Start now with:  sudo systemctl start wall-e     Live log:  journalctl -u wall-e -f"
echo "(Under the service there is no terminal, so wake it with /activate in Telegram.)"
