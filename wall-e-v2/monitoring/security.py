"""
SafetyMonitor: watches for (1) an UNKNOWN FACE and (2) HARMFUL GAS, and raises the alarm.

Alarm = Telegram message (a photo for faces) + a line and bell in the terminal + optional buzzer on a GPIO pin.

Unknown face: the face recogniser says "unknown" whenever a face does not match a registered person, but it also flickers
for a registered person who turns their head. To avoid false alarms an alert needs ALL of:
  * the face is clearly not any registered person (best similarity <= UNKNOWN_MAX_SIM, well below the match threshold),
  * it is big enough (UNKNOWN_MIN_FACE of the frame width),
  * it is seen in UNKNOWN_CONFIRM_PASSES face passes in a row,
  * the cooldown since the last alert has passed.
Nothing is sent while WALL-E is learning a new face (introduce), and nothing at all when nobody is registered.

Gas: needs GAS_ALERT_CONFIRM readings in a row at or below GAS_ALERT_RATIO (or the MQ-2 DO pin active); repeats every
GAS_ALERT_REPEAT_SEC while it lasts and sends an ALL CLEAR when the air has been fine for GAS_ALERT_CONFIRM readings.
"""
import logging
import threading
import time

import config as cfg
from monitoring.capture import encode_jpeg, save_jpeg

logger = logging.getLogger(__name__)


class SafetyMonitor:
    def __init__(self, env=None, perception=None, camera=None, faces=None,
                 notify_text=None, notify_photo=None, suppressed=None):
        self.env, self.perc, self.camera, self.faces = env, perception, camera, faces
        self.notify_text = notify_text or (lambda s: None)
        self.notify_photo = notify_photo or (lambda jpg, cap: None)
        self.suppressed = suppressed or (lambda: False)       # True while WALL-E is enrolling a new face
        self.enabled = True
        self.dormant_ok = getattr(cfg, "ALERTS_WHILE_DORMANT", True)
        self.is_active = lambda: True                         # set by the main program
        self._running = False
        self._buzzer = None
        # face state
        self._last_ts, self._streak, self._last_face_alert, self._warned_nobody = 0.0, 0, 0.0, False
        # gas state
        self._gas_streak = self._clear_streak = 0
        self.gas_alarm = False
        self._last_gas_alert = 0.0

    # ------------------------------------------------------------------ control
    def start(self):
        pin = getattr(cfg, "ALERT_BUZZER_PIN", None)
        if pin is not None:
            try:
                from gpiozero import Buzzer
                self._buzzer = Buzzer(pin)
            except Exception as e:
                logger.error(f"Buzzer on GPIO{pin} unavailable: {e}")
        self._running = True
        threading.Thread(target=self._loop, name="safety", daemon=True).start()
        return self

    def stop(self):
        self._running = False
        if self._buzzer:
            try:
                self._buzzer.off()
            except Exception:
                pass

    def set_enabled(self, on):
        self.enabled = bool(on)

    def status_text(self):
        return (f"Alerts: {'ON' if self.enabled else 'OFF'} "
                f"(unknown faces: {'on' if getattr(cfg, 'UNKNOWN_ALERT_ENABLED', True) else 'off'}, "
                f"gas: {'ALARM' if self.gas_alarm else 'ok'})")

    # ------------------------------------------------------------------ alarm output
    def _local_alarm(self, text):
        print(f"\a\n!!! {text.splitlines()[0]} !!!", flush=True)
        logger.warning("ALERT: " + text.replace("\n", " | "))
        if self._buzzer:
            def beep():
                try:
                    for _ in range(6):
                        self._buzzer.on()
                        time.sleep(0.25)
                        self._buzzer.off()
                        time.sleep(0.15)
                except Exception:
                    pass
            threading.Thread(target=beep, daemon=True).start()

    # ------------------------------------------------------------------ loop
    def _loop(self):
        while self._running:
            try:
                if self.enabled and (self.dormant_ok or self.is_active()):
                    self._check_gas()
                    self._check_faces()
            except Exception as e:
                logger.exception(f"Safety monitor error: {e}")
            time.sleep(0.5)

    # ------------------------------------------------------------------ gas
    def _check_gas(self):
        if not self.env:
            return
        s = self.env.snapshot()
        need = getattr(cfg, "GAS_ALERT_CONFIRM", 3)
        if s["gas_hazard"]:
            self._gas_streak += 1
            self._clear_streak = 0
        elif s["gas_clear"]:
            self._clear_streak += 1
            self._gas_streak = 0
        now = time.time()
        if self._gas_streak >= need * 2:                       # loop runs 2x per second, readings come 1x per second
            if not self.gas_alarm or now - self._last_gas_alert > getattr(cfg, "GAS_ALERT_REPEAT_SEC", 60):
                self.gas_alarm = True
                self._last_gas_alert = now
                self._send_gas_alert(s)
        elif self.gas_alarm and self._clear_streak >= need * 2:
            self.gas_alarm = False
            self.notify_text("✅ ALL CLEAR - the air is back to normal.\n" + self.env.report())

    def _send_gas_alert(self, s):
        lines = ["🚨🚨 GAS ALERT! 🚨🚨", "Harmful gas or smoke detected by the MQ-2 sensor."]
        if s["ratio"] is not None:
            lines.append(f"Air quality: 🔴 HAZARDOUS (gas ratio {s['ratio']:.1f}; alarm at {cfg.GAS_ALERT_RATIO} or lower, clean air ≈ 9.8)")
            p = s["ppm"]
            lines.append(f"≈ LPG {p['lpg']:.0f} ppm · CO {p['co']:.0f} ppm · smoke {p['smoke']:.0f} ppm (rough estimate)")
        if s["do_active"]:
            lines.append("The sensor's own digital alarm pin is also triggered.")
        if s["dht_ok"]:
            lines.append(f"🌡 {s['temp_c']:.1f} °C   💧 {s['humidity']:.0f} %")
        lines.append("Leave the area, ventilate, switch off flames and appliances, avoid light switches.")
        text = "\n".join(lines)
        self._local_alarm(text)
        self.notify_text(text)

    # ------------------------------------------------------------------ unknown faces
    def _check_faces(self):
        if not (getattr(cfg, "UNKNOWN_ALERT_ENABLED", True) and self.perc and self.faces and self.camera):
            return
        ts = self.perc.faces_ts
        if ts == self._last_ts:
            return
        self._last_ts = ts
        if self.suppressed():
            self._streak = 0
            return
        if not self.faces.names():
            if not self._warned_nobody:
                logger.info("Unknown-face alerts are idle: nobody is registered yet (python3 train_faces.py capture <name>)")
                self._warned_nobody = True
            return
        people = self.perc.snapshot_people()
        width = self.perc.frame_size[0] or 640
        strangers = [p for p in people if p["name"] == "unknown"
                     and p.get("sim", 0.0) <= getattr(cfg, "UNKNOWN_MAX_SIM", 0.30)
                     and (p["box"][2] - p["box"][0]) / width >= getattr(cfg, "UNKNOWN_MIN_FACE", 0.07)]
        self._streak = self._streak + 1 if strangers else 0
        now = time.time()
        if (self._streak >= getattr(cfg, "UNKNOWN_CONFIRM_PASSES", 3)
                and now - self._last_face_alert > getattr(cfg, "UNKNOWN_ALERT_COOLDOWN", 60)):
            self._last_face_alert = now
            self._send_face_alert(strangers)

    def _send_face_alert(self, strangers):
        import cv2
        frame = self.camera.read()
        caption = (f"🚨 UNKNOWN PERSON detected!\n{time.strftime('%A %d %B %Y, %H:%M:%S')}\n"
                   f"{len(strangers)} unknown face{'s' if len(strangers) != 1 else ''} in front of WALL-E.")
        self._local_alarm(caption)
        if frame is None:
            self.notify_text(caption + "\n(camera gave no picture)")
            return
        for p in strangers:
            x1, y1, x2, y2 = p["box"]
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 3)
            cv2.putText(frame, "UNKNOWN", (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        jpg = encode_jpeg(frame)
        try:
            save_jpeg(jpg, "unknown")
        except Exception as e:
            logger.warning(f"Could not save the alert picture: {e}")
        self.notify_photo(jpg, caption)
