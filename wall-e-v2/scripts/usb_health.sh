#!/bin/bash
# One-shot report of everything USB: devices, power problems, disconnects, serial ports, microphones.
# Run it with ALL boards connected, ideally right after the problem happened:   bash scripts/usb_health.sh
echo "=== 1. USB devices (lsusb) ==="; lsusb
echo; echo "=== 2. Power: vcgencmd get_throttled  (0x0 = fine; bit 0/16 set = UNDER-VOLTAGE, the usual cause of USB devices dropping) ==="
vcgencmd get_throttled 2>/dev/null || echo "vcgencmd not available"
echo; echo "=== 3. USB serial ports ==="; ls -l /dev/ttyUSB* /dev/ttyACM* /dev/wall-e-* 2>/dev/null || echo "none"
echo; echo "=== 4. Recent USB events (disconnects, over-current, resets) ==="
dmesg 2>/dev/null | grep -iE "usb|ttyUSB|cp210|ch341|under-voltage|over-current|brownout|reset" | tail -25
echo; echo "=== 5. Audio recording devices ==="; arecord -l 2>/dev/null || echo "arecord not available"
echo; echo "=== 6. Who holds the serial ports ==="; (command -v fuser >/dev/null && fuser -v /dev/ttyUSB* /dev/ttyACM* 2>&1) || echo "(install psmisc for fuser)"
echo; echo "How to read it: a line 'Under-voltage detected' or 'USB disconnect' in section 4 = power/cable problem (use a powered USB hub"
echo "and the Pi 5V/5A supply, run scripts/fix_usb_power.sh). 'ttyUSB0 ... disconnected' while the arm moves = the arm ESP32 browns out."
