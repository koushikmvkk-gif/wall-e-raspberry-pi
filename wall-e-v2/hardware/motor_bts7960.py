"""
WALL-E Motor Controller for Raspberry Pi 5
Controls 2x BTS7960 motor drivers through an ESP32 over USB serial.
Protocol: "M <left> <right>\n" (-255..255) and "S\n" (stop)

v2: a small reader thread listens to the ESP32 and remembers the floor-sensor reports
    (HAZARD FL ..., CLEAR FL ..., HAZARD_STOP) so WALL-E can answer "can you see stairs?".
    The ESP32 firmware is unchanged.
"""
import glob
import threading
import time
import logging
import os
import serial

import config as cfg

logger = logging.getLogger(__name__)


class MotorController:
    def __init__(self, port="/dev/ttyUSB0", baud=115200):
        self.port = port
        self.baud = baud
        self.current_speeds = {"left": 0, "right": 0}
        self._lock = threading.Lock()
        self.hazards = set()            # floor sensors currently reporting a drop / rise (FL FR RL RR)
        self.last_hazard_stop = 0.0
        self._reading = True
        self._serial = self._open(port, baud)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _open(self, port, baud):
        """
        Find the WHEEL ESP32. A port is only accepted when it answers "?" with "STATUS L=..", so with both ESP32 boards
        connected the wheels can never end up on the arm board (plug order does not matter).
        """
        from hardware import usb_ports
        real = os.path.realpath
        found = {"arm": None, "motor": None}
        if not usb_ports.named_ports_ok():
            found = usb_ports.discover()               # asks every USB serial port who it is (once, about 1-4 s)
        arm = real(found["arm"]) if found.get("arm") else None
        reserved = {real(p) for p in (getattr(cfg, "FACE_PORT", ""), getattr(cfg, "MEGA_PORT", ""),
                                      getattr(cfg, "MOTION_PORT", "")) if p and os.path.exists(p)}
        if arm:
            reserved.add(arm)
        candidates = []
        for c in [port, found.get("motor")] + sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")):
            if c and os.path.exists(c) and real(c) not in reserved and real(c) not in {real(x) for x in candidates} \
                    and real(c) not in usb_ports.claimed():
                candidates.append(c)
        if port and os.path.exists(port) and real(port) in reserved:
            logger.warning(f"{port} points at the ARM board, not the wheels: fix the udev rules. Searching instead.")
        last_error, fallback = None, None
        for cand in candidates:
            try:
                ser = usb_ports.open_exclusive(cand, baud, 1)
                time.sleep(1.5)                        # the ESP32 may reset when the port opens
                ser.reset_input_buffer()
                for _ in range(3):
                    ser.write(b"?\n")
                    ser.flush()
                    end = time.time() + 1.0
                    while time.time() < end:
                        if "STATUS L=" in ser.readline().decode(errors="ignore"):
                            self.port = cand
                            usb_ports.claim(cand)
                            logger.info(f"Motor controller initialized on {cand} at {baud} baud")
                            if fallback:
                                fallback.close()
                            return ser
                if fallback is None:
                    fallback = ser                     # opened but silent: keep as a last resort (older firmware)
                    fallback_cand = cand
                else:
                    ser.close()
            except Exception as e:
                last_error = e
                logger.warning(f"Motor controller: {cand} not usable: {e}")
        if fallback is not None:
            self.port = fallback_cand
            usb_ports.claim(fallback_cand)
            logger.warning(f"No port answered as the wheel board; using {fallback_cand} anyway")
            return fallback
        raise RuntimeError(f"No motor controller found: {last_error or 'no USB serial port free (is the ARM board taking it?)'}")

    # ---- messages coming back from the ESP32 ---------------------------------
    def _read_loop(self):
        while self._reading:
            try:
                line = self._serial.readline().decode(errors="ignore").strip()
            except Exception:
                time.sleep(0.2)
                continue
            if not line:
                continue
            if line.startswith("HAZARD_STOP"):
                self.last_hazard_stop = time.time()
                logger.warning("ESP32: HAZARD_STOP")
            elif line.startswith("HAZARD "):
                self.hazards.add(line.split()[1])
                logger.warning(f"ESP32: {line}")
            elif line.startswith("CLEAR "):
                self.hazards.discard(line.split()[1])
            elif line.startswith("CAL "):
                self.hazards.clear()

    def floor_hazard(self):
        """True while a floor sensor sees stairs down / a pit / raised ground."""
        return bool(self.hazards) and getattr(cfg, "CLIFF_SENSORS_ENABLED", True)

    # ---- commands ------------------------------------------------------------
    def _send_command(self, cmd):
        """Write one command line straight to the ESP32 (no queue, so STOP is instant)."""
        with self._lock:
            try:
                self._serial.write(f"{cmd}\n".encode())
                self._serial.flush()
                logger.debug(f"Sent: {cmd}")
                return True
            except Exception as e:
                logger.error(f"Failed to send command '{cmd}': {e}")
                return False

    def move(self, left_speed, right_speed):
        """Speed range: -255 to 255"""
        left_speed = max(-255, min(255, int(left_speed)))
        right_speed = max(-255, min(255, int(right_speed)))
        self.current_speeds = {"left": left_speed, "right": right_speed}      # logical (what the program asked)
        if getattr(cfg, "WHEEL_SWAP_SIDES", False):                            # the two sides are wired reversed
            left_speed, right_speed = right_speed, left_speed
        self._send_command(f"M {left_speed} {right_speed}")

    def forward(self, speed=200):
        self.move(speed, speed)

    def backward(self, speed=200):
        self.move(-speed, -speed)

    def turn_left(self, speed=180):
        self.move(-speed, speed)

    def turn_right(self, speed=180):
        self.move(speed, -speed)

    def stop(self):
        self._send_command("S")
        self.current_speeds = {"left": 0, "right": 0}

    def soft_stop(self, duration=0.5):
        """Gradual stop"""
        start_left = self.current_speeds["left"]
        start_right = self.current_speeds["right"]
        for i in range(9, 0, -1):
            self.move(int(start_left * i / 10), int(start_right * i / 10))
            time.sleep(duration / 10)
        self.stop()

    def disconnect(self):
        """Stop motors and close the serial port"""
        try:
            self.stop()
            time.sleep(0.3)
            self._reading = False
            self._reader.join(timeout=1.5)
            self._serial.close()
        except Exception as e:
            logger.error(f"Disconnect error: {e}")
        logger.info("Motor controller disconnected")
