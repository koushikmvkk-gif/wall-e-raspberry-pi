"""
WALL-E automatic pick-up: slow, precise, camera-guided (no random arm movement).

 1. APPROACH  (V3 camera + front sensor): turn on the spot until the object is centred, drive forward in short
              steps until the front sensor reads PICK_STANDOFF_CM or the object is low in the picture.
 2. ALIGN     (USB hand camera): the arm BASE servo is moved in tiny corrections (at most PICK_MAX_CORRECTION
              degrees per camera frame, 1 degree per update) until the object has stayed centred for
              PICK_CONFIRM_FRAMES frames. If the object is not visible the arm STAYS STILL; if it stays lost, the body
              makes a small turn toward where the object was last seen. If the base servo reaches its limit the body
              turns instead.
 3. REACH     the SHOULDER servo descends in small steps (PICK_REACH_STEP) ONLY while the object is centred. If it drifts
              the base is corrected first; if it is lost the arm backs up one step and looks again.
 4. GRIP      the N20 gripper closes (clockwise), the arm lifts slowly, and optionally carries it to a named place.
Saying "stop" aborts at any moment.
"""
import logging
import time

import config as cfg

logger = logging.getLogger(__name__)


def _norm(box, frame):
    """box -> (x_off -1..1, height_ratio, bottom_ratio)"""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    return ((x1 + x2) / 2 - w / 2) / (w / 2), (y2 - y1) / h, y2 / h


class AutoPicker:
    def __init__(self, motor, sensors, perception, usb_cam, arms, abort):
        self.motor, self.sensors, self.perc = motor, sensors, perception
        self.usb, self.arms, self.abort = usb_cam, arms, abort
        self.holding = None
        self.reason = ""

    # ------------------------------------------------------------------ helpers
    def _aborted(self):
        if self.abort.is_set():
            self.reason = "stopped"
            return True
        return False

    def _pulse(self, left, right, sec):
        self.motor.move(left, right)
        time.sleep(sec)
        self.motor.stop()

    def _turn_body(self, direction, sec):
        """direction +1 = right, -1 = left"""
        s = cfg.PICK_TURN_SPEED
        self._pulse(direction * s, -direction * s, sec)

    def _front_cm(self):
        if not self.sensors:
            return -1
        return self.sensors.sensors["front"].measure_distance(samples=2)

    def _find(self, cam, label):
        """-> (camera_ok, (x_off, height, bottom) or None)"""
        frame = cam.read() if cam is not None else None
        if frame is None:
            return False, None
        box = self.perc.detect_label(frame, label)
        return True, (None if box is None else _norm(box, frame))

    def _slow(self, servo, target):
        servo.move(target, step=cfg.PICK_SERVO_STEP, delay=cfg.PICK_SERVO_DELAY)

    def _pose_slow(self, arm, shoulder=None, base=None):
        self.arms.pose(arm, shoulder, base, step=2, delay=cfg.PICK_SERVO_DELAY)

    # ------------------------------------------------------------------ 1. approach
    def _approach(self, label):
        t0 = time.time()
        search_start = None
        misses = 0
        last_side = -1
        while time.time() - t0 < cfg.PICK_APPROACH_TIMEOUT:
            if self._aborted():
                return False
            ok, info = self._find(self.perc.camera, label)
            if info is None:
                misses += 1
                if misses < 2:                    # tolerate one missed frame
                    time.sleep(0.2)
                    continue
                if search_start is None:
                    search_start = time.time()
                if time.time() - search_start > cfg.PICK_SEARCH_TIMEOUT:
                    self.reason = f"could not find {label}"
                    return False
                self._turn_body(last_side, 0.15)  # search by turning the BODY on the spot (arm does not move)
                time.sleep(0.35)
                continue
            misses, search_start = 0, None
            x_off, h_ratio, bottom = info
            last_side = 1 if x_off > 0 else -1
            if abs(x_off) > cfg.PICK_CENTER_DEADZONE:
                mag = min(1.0, abs(x_off))
                self._turn_body(last_side, 0.08 + 0.10 * mag)
                time.sleep(0.3)
                continue
            d = self._front_cm()
            if (0 < d <= cfg.PICK_STANDOFF_CM) or bottom >= cfg.PICK_NEAR_Y:
                logger.info(f"Approach done: front={d} cm, bottom={bottom:.2f}")
                return True
            self._pulse(cfg.PICK_DRIVE_SPEED, cfg.PICK_DRIVE_SPEED, 0.25)
            time.sleep(0.3)
        self.reason = "took too long to reach the object"
        return False

    # ------------------------------------------------------------------ 2. align with the hand camera
    def _centre_with_arm(self, label, base):
        """Return True when the object has stayed centred in the hand-camera picture for several frames."""
        t0 = time.time()
        lost = confirmed = nudges = 0
        last_side = 1
        cam_down_since = None
        while time.time() - t0 < cfg.PICK_ALIGN_TIMEOUT:
            if self._aborted():
                return False
            cam_ok, info = self._find(self.usb, label)
            if not cam_ok:                        # hand camera offline: wait for its auto-reconnect
                cam_down_since = cam_down_since or time.time()
                if time.time() - cam_down_since > 8:
                    self.reason = "hand camera went offline"
                    return False
                time.sleep(0.2)
                continue
            cam_down_since = None
            if info is None:
                confirmed = 0
                lost += 1
                if lost < cfg.PICK_LOST_FRAMES:   # the arm holds still: no searching with the arm
                    time.sleep(0.15)
                    continue
                if nudges >= 8:
                    self.reason = f"lost {label} under the hand camera"
                    return False
                nudges += 1                       # still lost: a small BODY turn toward where it was last seen
                self._turn_body(last_side, cfg.PICK_BODY_ALIGN_SEC)
                time.sleep(0.4)
                lost = 0
                continue
            lost = 0
            x_off = info[0]
            last_side = 1 if x_off > 0 else -1
            if abs(x_off) <= cfg.PICK_CENTER_DEADZONE:
                confirmed += 1
                if confirmed >= cfg.PICK_CONFIRM_FRAMES:
                    return True
                time.sleep(0.12)
                continue
            confirmed = 0
            corr = -cfg.PICK_BASE_DIR * cfg.PICK_BASE_GAIN * x_off
            corr = max(-cfg.PICK_MAX_CORRECTION, min(cfg.PICK_MAX_CORRECTION, corr))
            target = base.angle + corr
            if target > cfg.ARM_BASE_MAX or target < cfg.ARM_BASE_MIN:
                self._turn_body(last_side, cfg.PICK_BODY_ALIGN_SEC)    # base servo at its limit: turn the body
                time.sleep(0.4)
            else:
                self._slow(base, target)
                time.sleep(0.25)                  # let the camera show the new position before judging again
        self.reason = "could not centre the object under the hand camera"
        return False

    # ------------------------------------------------------------------ 3. reach down
    @staticmethod
    def _lerp(a, b, t):
        return a + (b - a) * t

    def _reach_down(self, label, arm):
        """Descend in small steps, only while the object is centred. -> 'ready' | 'far' | 'lost' | 'abort'"""
        a = self.arms.arms[arm]
        base = a["base"]
        R, X = cfg.ARM_READY, cfg.ARM_REACH
        t, last_ratio, lost, retreats = 0.0, 0.0, 0, 0
        while True:
            if self._aborted():
                return "abort"
            cam_ok, info = self._find(self.usb, label)
            if not cam_ok:
                time.sleep(0.2)
                lost += 1
                if lost > 40:
                    self.reason = "hand camera went offline"
                    return "abort"
                continue
            if info is None:
                lost += 1
                if last_ratio >= cfg.GRASP_BOX_RATIO * 0.8 and lost >= 2:
                    return "ready"                # the hand now hides the object: it is close enough
                if lost >= cfg.PICK_LOST_FRAMES:
                    retreats += 1
                    if retreats > 3:
                        return "lost"
                    t = max(0.0, t - 2 * cfg.PICK_REACH_STEP)       # back up a little for a wider view
                    self._pose_slow(arm, self._lerp(R["shoulder"], X["shoulder"], t))
                    lost = 0
                else:
                    time.sleep(0.15)              # hold still and look again
                continue
            lost = 0
            x_off, last_ratio = info[0], info[1]
            if last_ratio >= cfg.GRASP_BOX_RATIO and abs(x_off) <= cfg.PICK_CENTER_DEADZONE * 1.5:
                return "ready"
            if abs(x_off) > cfg.PICK_CENTER_DEADZONE * 1.5:          # drifted: correct sideways, do NOT descend yet
                corr = -cfg.PICK_BASE_DIR * cfg.PICK_BASE_GAIN * x_off
                corr = max(-cfg.PICK_MAX_CORRECTION, min(cfg.PICK_MAX_CORRECTION, corr))
                self._slow(base, base.angle + corr)
                time.sleep(0.25)
                continue
            if t >= 1.0:
                return "ready" if last_ratio >= cfg.GRASP_BOX_RATIO * 0.7 else "far"
            t = min(1.0, t + cfg.PICK_REACH_STEP)                    # one small, centred step down
            self._pose_slow(arm, self._lerp(R["shoulder"], X["shoulder"], t))
            time.sleep(0.2)

    def _align_and_reach(self, label, arm):
        a = self.arms.arms[arm]
        base, grip = a["base"], a["gripper"]
        if grip:
            grip.open()
        self._pose_slow(arm, cfg.ARM_READY["shoulder"], cfg.ARM_READY["base"])
        for attempt in range(cfg.PICK_REACH_RETRIES + 1):
            if not self._centre_with_arm(label, base):
                return False
            result = self._reach_down(label, arm)
            if result == "abort":
                return False
            if result == "ready":
                return True
            self._pose_slow(arm, cfg.ARM_READY["shoulder"])   # lift, then adjust the BODY
            if result == "far":
                d = self._front_cm()
                if 0 < d <= cfg.ULTRASONIC_MIN_SAFE_DISTANCE + 3:
                    self.reason = "object is out of reach and something is in the way"
                    return False
                self._pulse(cfg.PICK_DRIVE_SPEED, cfg.PICK_DRIVE_SPEED, cfg.PICK_NUDGE_SEC)
                time.sleep(0.4)
        self.reason = "could not get the object into reach"
        return False

    # ------------------------------------------------------------------ 4. public API
    def pick(self, label, place=None):
        """True on success. `place` = name from PLACE_POINTS (None = keep holding the object)."""
        self.reason = ""
        arm = cfg.PICK_ARM
        if not self.arms or arm not in self.arms.arms:
            self.reason = "arms not available"
            return False
        if self.usb is None:
            self.reason = "hand camera not available"
            return False
        a = self.arms.arms[arm]
        ok = False
        try:
            if not self._approach(label):
                return False
            if not self._align_and_reach(label, arm):
                return False
            if a["gripper"]:
                a["gripper"].close()
            time.sleep(0.3)
            self._pose_slow(arm, cfg.ARM_CARRY["shoulder"])   # lift slowly
            self.holding = label
            ok = True
            if place:
                self.place(place)
            return True
        finally:
            self.motor.stop()
            if not ok:
                if a["gripper"]:
                    a["gripper"].open()
                self.arms.home()
        # (arm stays in the carry pose when it is holding the object)

    def place(self, place=None, arm=None):
        """Carry the held object to a named place and release it. place=None -> just open the gripper."""
        arm = arm or cfg.PICK_ARM
        a = self.arms.arms[arm]
        if place:
            self._pose_slow(arm, cfg.PLACE_SHOULDER, cfg.PLACE_POINTS.get(place, cfg.PLACE_POINTS["box"]))
        if a["gripper"]:
            a["gripper"].open()
        time.sleep(0.3)
        self.holding = None
        self._pose_slow(arm, cfg.ARM_CARRY["shoulder"])
        h = cfg.ARM_HOME[arm]
        self._pose_slow(arm, h["shoulder"], h["base"])
