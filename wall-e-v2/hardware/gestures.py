"""
Arm gestures: HELLO (wave) and HANDSHAKE.  Servo names S1..S4 are mapped to physical servos in config.GESTURE_SERVOS.

  initial position : S1 180, S2 180, S3 0, S4 180                 (config.GESTURE_INIT)
  hello            : initial -> (S2 90, S1 0) -> [ (S2 135, S1 0) -> (S2 135, S1 30) ] x3 -> initial
  handshake        : initial -> (S2 90, S1 0), hold 5 s -> initial

Servos not named in a pose stay where they are. All moves are slow, smooth, multi-servo interpolations.
"""
import logging
import threading
import time

import config as cfg

logger = logging.getLogger(__name__)


class Gestures:
    def __init__(self, arms, pwm, abort=None):
        self.arms, self.pwm = arms, pwm
        self.abort = abort or threading.Event()
        self._lock = threading.Lock()
        self._servos = {}

    # ------------------------------------------------------------------ servo lookup
    def _servo(self, name):
        if name not in self._servos:
            arm, joint = cfg.GESTURE_SERVOS[name]
            self._servos[name] = self.arms.arms[arm][joint]
        return self._servos[name]

    # ------------------------------------------------------------------ motion
    def _goto(self, pose, hold=0.0):
        """Move every servo named in `pose` together (all arrive at about the same time)."""
        targets = {n: max(0, min(180, a)) for n, a in pose.items()}
        servos = {n: self._servo(n) for n in targets}
        step = cfg.GESTURE_STEP
        while not self.abort.is_set():
            moving = False
            for n, tgt in targets.items():
                sv = servos[n]
                diff = tgt - sv.angle
                if abs(diff) > 0.1:
                    moving = True
                    sv.angle += max(-step, min(step, diff))
                    self.pwm.set_angle(sv.ch, sv.angle)
            if not moving:
                break
            time.sleep(cfg.GESTURE_DELAY)
        end = time.time() + hold
        while time.time() < end and not self.abort.is_set():
            time.sleep(0.05)

    def _init_pose(self):
        self._goto(cfg.GESTURE_INIT)

    # ------------------------------------------------------------------ gestures
    def hello(self):
        with self._lock:
            self._init_pose()
            for pose in cfg.HELLO_POSES:
                self._goto(pose)
            for _ in range(cfg.HELLO_WAVES):
                for pose in cfg.HELLO_WAVE:
                    self._goto(pose)
            self._goto(cfg.HELLO_END_POSE)
            self._init_pose()

    def handshake(self):
        with self._lock:
            self._init_pose()
            self._goto(cfg.HANDSHAKE_POSE, hold=cfg.HANDSHAKE_HOLD_SEC)
            self._init_pose()
