"""
Step-by-step check of the USB link between the Raspberry Pi and the ARM ESP32 (the one with the PCA9685 + L298N + OLED).
Stop wall_e_main.py first (only one program may use the port).

    python3 test_arm_link.py                 # looks for the arm unit by itself
    python3 test_arm_link.py /dev/ttyUSB1    # test one specific port

It prints exactly what the ESP32 says, so you can see WHICH step fails. Nothing moves unless you answer "y" at the end.
"""
import glob
import os
import sys
import time

import serial

import config as cfg
from hardware.motion_unit import probe_port
from hardware import usb_ports


def line(ok, text):
    print(("  [ OK ]  " if ok else "  [FAIL]  ") + text)


print("\n1) USB serial ports on this Pi")
ports = sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
named = sorted(glob.glob("/dev/wall-e-*"))
line(bool(ports), f"ports: {ports or 'NONE'}")
for n in named:
    print(f"          {n} -> {os.path.realpath(n)}")
if not os.path.exists(cfg.MOTION_PORT):
    print(f"  [info]  config MOTION_PORT = {cfg.MOTION_PORT} does not exist (udev rule not installed). That is fine: every port is tried.")
if not ports and len(sys.argv) < 2:
    print("\n  No USB serial device at all. Try another USB cable (many are power-only!) and another Pi USB port.\n"
          "  Then run:  dmesg | tail -20   (it should mention ttyUSB0 or ttyACM0 when you plug the ESP32 in).")
    sys.exit(1)

print("\n2) Which board is on which port? (every port is asked who it is - plug order does not matter)")
found = usb_ports.discover() if len(sys.argv) < 2 else {"arm": sys.argv[1], "motor": None, "report": {}}
for port_, who in found["report"].items():
    print(f"          {port_}: {who}")
if len(sys.argv) < 2:
    line(bool(found["arm"]), f"arm ESP32 -> {found['arm'] or 'NOT FOUND'}")
    line(bool(found["motor"]), f"wheel ESP32 -> {found['motor'] or 'not found (fine if the wheels are not connected)'}")
    if found["arm"] and found["motor"]:
        print("          Both boards were identified correctly, even if the numbers are swapped.")
print("\n   Now talking to the arm board ...")
reserved = {os.path.realpath(found["motor"])} if found.get("motor") else set()
cands = [found["arm"]] if found.get("arm") else [p for p in ports if os.path.realpath(p) not in reserved]
ser = None
for c in cands:
    try:
        print(f"  trying {c} ...")
        ser, seen = probe_port(c, cfg.MOTION_BAUD, 10.0)
    except Exception as e:
        line(False, f"{c}: cannot open: {e}")
        if "Permission" in str(e):
            print("          fix:  sudo usermod -aG dialout $USER   then log out and in again (or reboot)")
        continue
    if ser:
        line(True, f"arm unit answered on {c}")
        for s in seen[-4:]:
            print(f"          ESP32 said: {s}")
        break
    line(False, f"{c}: no answer. It sent: {seen[-4:] if seen else 'nothing'}")
if not ser:
    print("\n  The arm ESP32 did not answer on any port. Check:\n"
          "   - arm_esp32.ino is uploaded to THIS board (the Serial Monitor must show 'READY WALLE-ARM' at 115200 baud)\n"
          "   - Arduino Serial Monitor / another program is not holding the port (close it, stop wall_e_main.py)\n"
          "   - the board is not one of the other ESP32s (motor / face): unplug the others to test\n"
          "   - the USB cable carries data")
    sys.exit(1)

print("\n3) What the ESP32 reports about itself")
ser.write(b"?\n")
status = ""
end = time.time() + 3
while time.time() < end and not status:
    s = ser.readline().decode(errors="ignore").strip()
    if s.startswith("STATUS"):
        status = s
line(bool(status), status or "no STATUS answer (old firmware? upload the new arm_esp32.ino)")
if status:
    line("pca=OK" in status, "servo board (PCA9685): " + ("found" if "pca=OK" in status else
         "NOT FOUND -> check PCA9685 VCC=3V3, GND, SDA=GPIO21, SCL=GPIO22"))
    line("oled=none" not in status, "OLED: " + ("not found -> open the web page (standalone mode) > Diagnostics; "
         "check VCC=3V3, GND, SDA=GPIO19, SCL=GPIO23" if "oled=none" in status else status.split("oled=")[1].split()[0]))

print("\n4) Heartbeat: the ESP32 must switch to AUTO mode while the Pi talks to it")
for _ in range(4):
    ser.write(b"H\n")
    time.sleep(1.0)
ser.write(b"?\n")
end, mode = time.time() + 2, ""
while time.time() < end and not mode:
    s = ser.readline().decode(errors="ignore").strip()
    if s.startswith("STATUS"):
        mode = s
line("mode=AUTO" in mode, mode or "no answer")

print("\n5) Servo test")
if input("  Move the NECK PAN servo a few degrees (90 -> 100 -> 80 -> 90)? Keep the head area clear. [y/N] ").strip().lower() == "y":
    for a in (90, 100, 80, 90):
        ser.write(f"A 0 {a}\n".encode())
        print(f"   neck pan -> {a}")
        time.sleep(0.7)
    print("  Did the head turn?  YES = the whole chain works (Pi -> USB -> ESP32 -> PCA9685 -> servo).\n"
          "  NO  = the link is fine but the servo side is not: servo power (6 V on PCA9685 V+, ground shared), servo plug on channel 0, PCA9685 wiring.")
ser.close()
print("\nDone.")
