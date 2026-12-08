"""
Works out WHICH USB serial port is WHICH board by asking each one, never by plug order.

Why: both ESP32 boards (wheels, arm) look the same to Linux (/dev/ttyUSB0, /dev/ttyUSB1 ...). Which one gets which number
depends on the order they were plugged in or booted. Before, the first port that merely OPENED was used, so with both boards
connected the wheels could end up on the arm board (and the arm on the wheel board) and nothing worked.

Every port is asked "PING" and "?":
    arm ESP32     answers  "PONG WALLE-ARM" ...  and  "STATUS mode=..."
    wheel ESP32   answers  "STATUS L=0 R=0"
Boards that answer neither (face ESP32, Arduino Mega ...) are left alone.
The result is computed once per run and shared by MotorController and MotionUnit. Ports are opened with an exclusive lock,
so two parts of the program can never use the same port at the same time.
"""
import glob
import logging
import os
import threading
import time

import serial

import config as cfg

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_claimed = set()
_result = None


def claim(path):
    """Remember that a part of the program is using this port, so nobody else probes or opens it."""
    _claimed.add(os.path.realpath(path))


def claimed():
    return set(_claimed)


def open_exclusive(path, baud, timeout=0.3):
    """Open a serial port that no other program/thread can open at the same time. DTR/RTS low = do not reset the ESP32 if possible."""
    ser = serial.Serial()
    ser.port, ser.baudrate, ser.timeout = path, baud, timeout
    ser.dtr = False
    ser.rts = False
    ser.exclusive = True
    ser.open()
    return ser


def classify(lines):
    text = "\n".join(lines)
    if "WALLE-ARM" in text:
        return "arm"
    if "STATUS L=" in text:
        return "motor"
    return None


def identify(path, baud=None, listen=4.0):
    """-> (role or None, lines heard). Role is 'arm' or 'motor'."""
    baud = baud or cfg.MOTOR_BAUD
    ser = open_exclusive(path, baud, 0.2)
    lines, nxt, end = [], 0.0, time.time() + listen
    try:
        while time.time() < end:
            now = time.time()
            if now >= nxt:
                ser.write(b"PING\n?\n")
                ser.flush()
                nxt = now + 0.8
            line = ser.readline().decode(errors="ignore").strip()
            if line:
                lines.append(line)
                role = classify(lines)
                if role:
                    return role, lines
        return None, lines
    finally:
        ser.close()


def _all_ports():
    skip = {os.path.realpath(p) for p in (getattr(cfg, "FACE_PORT", ""), getattr(cfg, "MEGA_PORT", "")) if p and os.path.exists(p)}
    skip |= _claimed
    return [p for p in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")) if os.path.realpath(p) not in skip]


def discover(force=False):
    """-> {"arm": path or None, "motor": path or None, "report": {port: text}}. Done once, then cached."""
    global _result
    with _lock:
        if _result is not None and not force:
            return _result
        res = {"arm": None, "motor": None, "report": {}}
        ports = _all_ports()

        def work(p):
            try:
                role, lines = identify(p)
            except Exception as e:
                res["report"][p] = f"cannot open ({e})"
                return
            res["report"][p] = role or f"unknown (said: {lines[-3:] if lines else 'nothing'})"
            if role and not res[role]:
                res[role] = p

        threads = [threading.Thread(target=work, args=(p,), daemon=True) for p in ports]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
        logger.info(f"USB serial boards: {res['report'] or 'none found'}")
        _result = res
        return res


def named_ports_ok():
    """True when the udev names (/dev/wall-e-motor and /dev/wall-e-arm) exist and point to two different devices."""
    a, b = getattr(cfg, "MOTOR_PORT", ""), getattr(cfg, "MOTION_PORT", "")
    return bool(a and b and os.path.exists(a) and os.path.exists(b) and os.path.realpath(a) != os.path.realpath(b))
