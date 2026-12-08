"""
External ARM / NECK motion unit (ESP32 #3) connected to the Pi by a USB cable.
The ESP32 drives the PCA9685 (6 x MG996R) and the L298N (2 x N20 grippers). This module gives the rest of the
program the SAME interface as the old direct wiring:
    RemotePWM.set_angle(ch, angle)            (was PCA9685.set_angle)
    RemoteGripper.open() / .close() / .stop() (was N20Gripper)
so SmoothServo, NeckController, ArmController and AutoPicker work unchanged.

build_motion() returns an object with .pwm, .grippers and .close(); config.MOTION_UNIT picks
"esp32" (this unit) or "local" (PCA9685 on the Pi's I2C + L298N on the Pi's GPIO, the old wiring).
"""
import glob
import logging
import os
import threading
import time

import serial

import config as cfg

logger = logging.getLogger(__name__)


def probe_port(cand, baud, wait):
    """Open `cand` and ask for the arm unit for up to `wait` seconds (PING every 0.7 s, so it does not matter whether the
    ESP32 reset when the port opened or not). Returns (open serial or None, list of lines the port sent)."""
    from hardware import usb_ports
    ser = usb_ports.open_exclusive(cand, baud, 0.3)   # exclusive lock, DTR/RTS low: do not reset / disturb the board
    seen, next_ping, end = [], 0.0, time.time() + wait
    while time.time() < end:
        now = time.time()
        if now >= next_ping:
            ser.write(b"PING\n")
            ser.flush()
            next_ping = now + 0.7
        line = ser.readline().decode(errors="ignore").strip()
        if line:
            seen.append(line)
            if "WALLE-ARM" in line:                  # READY WALLE-ARM or PONG WALLE-ARM
                return ser, seen
    ser.close()
    return None, seen


class MotionUnit:
    """Serial link to the ESP32 with a heartbeat (the ESP32 switches the grippers off if the Pi goes silent)."""

    def __init__(self, port=None, baud=None):
        self.port = port or cfg.MOTION_PORT
        self.baud = baud or cfg.MOTION_BAUD
        self._lock = threading.Lock()
        self._running = True
        self.status = ""
        self.ser = self._open()
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._heartbeat, daemon=True).start()
        self.send("?")                               # the answer (STATUS ...) is logged: shows PCA9685 / OLED state

    def _open(self):
        """Find the ARM ESP32: the udev name if it exists, else the port that answered 'WALLE-ARM'. Never the wheel board."""
        from hardware import usb_ports
        real = os.path.realpath
        found = {"arm": None, "motor": None}
        if not usb_ports.named_ports_ok():
            found = usb_ports.discover()
        reserved = {real(p) for p in (getattr(cfg, "FACE_PORT", ""), getattr(cfg, "MEGA_PORT", "")) if p and os.path.exists(p)}
        reserved |= usb_ports.claimed()                          # the wheel controller already holds its port
        if cfg.MOTOR_PORT and os.path.exists(cfg.MOTOR_PORT):
            reserved.add(real(cfg.MOTOR_PORT))
        if found.get("motor"):
            reserved.add(real(found["motor"]))
        order = []
        for c in [self.port if os.path.exists(self.port) else None, found.get("arm")] + \
                sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")):
            if c and os.path.exists(c) and real(c) not in reserved and real(c) not in {real(x) for x in order}:
                order.append(c)
        tried = []
        for i, cand in enumerate(order):
            wait = getattr(cfg, "MOTION_FIND_SEC", 10.0) if i == 0 else 4.0
            try:
                ser, seen = probe_port(cand, self.baud, wait)
            except Exception as e:
                tried.append(f"{cand}: cannot open ({e})")
                logger.warning(f"Arm unit: {cand} cannot be opened: {e}")
                continue
            if ser:
                self.port = cand
                usb_ports.claim(cand)
                logger.info(f"Arm motion unit found on {cand}")
                return ser
            msg = f"{cand}: no answer, it sent {seen[-4:] if seen else 'nothing'}"
            tried.append(msg)
            logger.warning(f"Arm unit: {msg}")
        raise RuntimeError("Arm motion unit (ESP32 #3) not found. " + " | ".join(tried or ["no free USB serial port (is the wheel board using the only one?)"]) +
                           "  -> run: python3 test_arm_link.py")

    def _read_loop(self):
        while self._running:
            try:
                line = self.ser.readline().decode(errors="ignore").strip()
            except Exception:
                time.sleep(0.2)
                continue
            if line.startswith("STATUS"):
                self.status = line
                logger.info(f"Arm unit: {line}")
            elif line.startswith("ERR") or "NOT FOUND" in line:
                logger.warning(f"Arm unit: {line}")

    def _heartbeat(self):
        while self._running:
            self.send("H")
            time.sleep(1.0)

    def send(self, cmd):
        with self._lock:
            try:
                self.ser.write(f"{cmd}\n".encode())
                return True
            except Exception as e:
                logger.error(f"Arm unit write failed ({cmd}): {e}")
                return False

    def close(self):
        self._running = False
        for side in ("R", "L"):
            self.send(f"G {side} 0 0")
        time.sleep(0.1)
        try:
            self.ser.close()
        except Exception:
            pass


class RemotePWM:
    """Drop-in for PCA9685: set_angle(channel, degrees)."""

    def __init__(self, unit):
        self.unit = unit
        self._last = {}

    def set_angle(self, ch, angle):
        a = int(round(max(0, min(180, angle))))
        if self._last.get(ch) != a:                 # skip repeats (saves serial traffic)
            self._last[ch] = a
            self.unit.send(f"A {ch} {a}")

    def release(self, ch):
        self._last.pop(ch, None)
        self.unit.send(f"X {ch}")


class RemoteGripper:
    """Drop-in for N20Gripper on the ESP32 + L298N. close = clockwise (grip), open = anticlockwise (release)."""

    def __init__(self, unit, side, invert=False):
        self.unit, self.name, self.invert = unit, side, invert
        self.letter = "R" if side == "right" else "L"
        self.state = "unknown"

    def _run(self, closing, duty, ms=0):
        direction = 1 if closing else -1
        if self.invert:
            direction = -direction
        self.unit.send(f"G {self.letter} {direction} {int(duty)} {int(ms)}")

    def stop(self):
        self.unit.send(f"G {self.letter} 0 0")

    def close(self, seconds=None, duty=None, hold=None):
        seconds = cfg.GRIP_CLOSE_SEC if seconds is None else seconds
        duty = cfg.GRIP_DUTY if duty is None else duty
        hold = cfg.GRIP_HOLD_DUTY if hold is None else hold
        self._run(True, duty, seconds * 1000)       # the ESP32 also stops it by itself after this time
        time.sleep(seconds)
        if hold > 0:
            self._run(True, hold, 0)                # keep squeezing gently (heartbeat keeps it alive)
        else:
            self.stop()
        self.state = "closed"

    def open(self, seconds=None, duty=None):
        seconds = cfg.GRIP_OPEN_SEC if seconds is None else seconds
        duty = cfg.GRIP_DUTY if duty is None else duty
        self._run(False, duty, seconds * 1000)
        time.sleep(seconds)
        self.stop()
        self.state = "open"

    def cleanup(self):
        self.stop()


class Motion:
    """What build_motion() returns."""

    def __init__(self, pwm, grippers, closer=None, unit=None):
        self.pwm, self.grippers, self._closer, self.unit = pwm, grippers, closer, unit

    def close(self):
        for g in self.grippers.values():
            try:
                g.cleanup()
            except Exception:
                pass
        if self._closer:
            self._closer()


def build_motion():
    """Create the servo driver + grippers according to config.MOTION_UNIT. Raises if the hardware is missing."""
    if cfg.MOTION_UNIT == "esp32":
        unit = MotionUnit()
        pwm = RemotePWM(unit)
        grippers = {side: RemoteGripper(unit, side, cfg.GRIPPER_INVERT.get(side, False))
                    for side in ("right", "left")}
        return Motion(pwm, grippers, unit.close, unit)
    from hardware.servo_control import PCA9685
    from hardware.gripper_n20 import N20Gripper
    pwm = PCA9685(addr=cfg.PCA9685_ADDR)
    grippers = {side: N20Gripper(side, p["en"], p["in1"], p["in2"], invert=cfg.GRIPPER_INVERT.get(side, False))
                for side, p in cfg.GRIPPER_PINS.items()}
    return Motion(pwm, grippers)
