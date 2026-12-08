#!/bin/bash
# Keeps the USB webcam (and every USB device) permanently powered on the Raspberry Pi 5.
# Fixes "camera works for a minute, then disappears". Run ONCE:   sudo bash scripts/fix_usb_power.sh   then reboot.
set -e
if [ "$EUID" -ne 0 ]; then echo "Run with sudo"; exit 1; fi
CMD=/boot/firmware/cmdline.txt
CFG=/boot/firmware/config.txt

# 1) never let Linux suspend USB ports to save power (the usual cause of the webcam switching off)
if ! grep -q "usbcore.autosuspend=-1" "$CMD"; then
  cp "$CMD" "$CMD.bak"
  sed -i '1 s/$/ usbcore.autosuspend=-1/' "$CMD"
  echo "added usbcore.autosuspend=-1 to $CMD"
fi

# 2) Pi 5: allow 1.6 A on the USB ports (default is 600 mA unless told otherwise; needs the 5 V 5 A supply)
if ! grep -q "usb_max_current_enable" "$CFG"; then
  cp "$CFG" "$CFG.bak"
  echo "usb_max_current_enable=1" >> "$CFG"
  echo "added usb_max_current_enable=1 to $CFG"
fi

# 3) also switch power/control to 'on' for each USB device as it appears
cat > /etc/udev/rules.d/90-usb-power-on.rules <<'RULE'
ACTION=="add", SUBSYSTEM=="usb", TEST=="power/control", ATTR{power/control}="on"
RULE
udevadm control --reload-rules
for f in /sys/bus/usb/devices/*/power/control; do echo on > "$f" 2>/dev/null || true; done
echo "Done. Reboot now:  sudo reboot"
echo "Afterwards check:  cat /sys/module/usbcore/parameters/autosuspend   (should print -1)"
