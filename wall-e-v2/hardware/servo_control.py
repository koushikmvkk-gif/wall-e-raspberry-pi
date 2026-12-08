"""
WALL-E servo control: PCA9685 (I2C) + 6x MG996R  (neck 2 + two arms of 2 servos each).
 CH0 neck pan (default 90)   CH1 neck nod (default 150)
 right arm: CH2 base (S1), CH3 shoulder (S2)      left arm: CH4 base (S3), CH5 shoulder (S4)
 End effectors are N20 gear motors on an L298N (hardware/gripper_n20.py): clockwise = grip, anticlockwise = release
Uses smbus2 directly (no Blinka), which is reliable on the Pi 5.
Servos need their OWN 6 V supply on the PCA9685 V+ terminal (common ground with the Pi).
"""
import logging
import time

import config as cfg

logger = logging.getLogger(__name__)


class PCA9685:
    MODE1, PRESCALE, LED0_ON_L = 0x00, 0xFE, 0x06

    def __init__(self, addr=0x40, bus=1, freq=50):
        self.addr, self.freq = addr, freq
        import smbus2                       # only needed for the local (non-ESP32) wiring
        self.bus = smbus2.SMBus(bus)
        self.bus.write_byte_data(addr, self.MODE1, 0x00)
        prescale = int(round(25_000_000.0 / (4096 * freq)) - 1)
        old = self.bus.read_byte_data(addr, self.MODE1)
        self.bus.write_byte_data(addr, self.MODE1, (old & 0x7F) | 0x10)  # sleep
        self.bus.write_byte_data(addr, self.PRESCALE, prescale)
        self.bus.write_byte_data(addr, self.MODE1, old)
        time.sleep(0.005)
        self.bus.write_byte_data(addr, self.MODE1, old | 0xA1)  # restart + auto-increment
        self.tick_us = 1_000_000.0 / freq / 4096

    def set_pulse_us(self, ch, us):
        off = int(us / self.tick_us)
        self.bus.write_i2c_block_data(self.addr, self.LED0_ON_L + 4 * ch,
                                      [0, 0, off & 0xFF, off >> 8])

    def set_angle(self, ch, angle):
        angle = max(0, min(180, angle))
        self.set_pulse_us(ch, cfg.SERVO_MIN_US + (cfg.SERVO_MAX_US - cfg.SERVO_MIN_US) * angle / 180.0)

    def release(self, ch):
        self.bus.write_i2c_block_data(self.addr, self.LED0_ON_L + 4 * ch, [0, 0, 0, 0])


class SmoothServo:
    """Moves a servo in small steps (protects gears and the power supply)."""

    def __init__(self, pwm, ch, home, lo=0, hi=180):
        self.pwm, self.ch, self.home, self.lo, self.hi = pwm, ch, home, lo, hi
        self.angle = home
        pwm.set_angle(ch, home)

    def move(self, target, step=3, delay=0.012, clamp=True):
        """clamp=False lets gestures use the full 0..180 range (the normal limits protect the arm)."""
        target = max(self.lo, min(self.hi, target)) if clamp else max(0, min(180, target))
        while abs(target - self.angle) > 0.1:
            self.angle += max(-step, min(step, target - self.angle))
            self.pwm.set_angle(self.ch, self.angle)
            time.sleep(delay)


class NeckController:
    def __init__(self, pwm):
        self.pan = SmoothServo(pwm, cfg.SERVO_CH["neck_pan"], cfg.NECK_HOME["pan"], 30, 150)
        self.tilt = SmoothServo(pwm, cfg.SERVO_CH["neck_tilt"], cfg.NECK_HOME["tilt"], 100, 170)

    def nod(self, times=2):  # "yes"
        for _ in range(times):
            self.tilt.move(cfg.NECK_HOME["tilt"] - 30, step=6)
            self.tilt.move(cfg.NECK_HOME["tilt"], step=6)

    def shake(self, times=2):  # "no"
        for _ in range(times):
            self.pan.move(cfg.NECK_HOME["pan"] - 30, step=6)
            self.pan.move(cfg.NECK_HOME["pan"] + 30, step=6)
        self.pan.move(cfg.NECK_HOME["pan"], step=6)

    def look(self, pan=None, tilt=None):
        if pan is not None:
            self.pan.move(pan)
        if tilt is not None:
            self.tilt.move(tilt)

    def home(self):
        self.look(cfg.NECK_HOME["pan"], cfg.NECK_HOME["tilt"])


class ArmController:
    """
    Two arms. Each arm = base (swings sideways) + shoulder (raises/lowers) + an N20 gripper motor (end effector).
    The LEFT hand carries the USB camera.
    arms[side] = {"base", "shoulder": SmoothServo, "gripper": gripper or None}
    Both arms start at their rest pose (config.ARM_HOME = the initial position S1 180, S2 180, S3 0, S4 180).
    """

    def __init__(self, pwm, grippers=None):
        self.grippers = grippers or {}
        self.arms = {}
        for side in ("right", "left"):
            base_ch, shoulder_ch = cfg.SERVO_CH[side + "_arm"]
            h = cfg.ARM_HOME[side]
            self.arms[side] = {
                "base": SmoothServo(pwm, base_ch, h["base"], 0, 180),
                "shoulder": SmoothServo(pwm, shoulder_ch, h["shoulder"], 0, 180),
                "gripper": self.grippers.get(side)}

    def pose(self, side, shoulder=None, base=None, step=3, delay=0.012):
        """Move the two servos of one arm, base first, then shoulder."""
        a = self.arms[side]
        if base is not None:
            a["base"].move(base, step=step, delay=delay)
        if shoulder is not None:
            a["shoulder"].move(shoulder, step=step, delay=delay)

    def home(self):
        """Both arms back to the initial position. The grippers are NOT touched (they may be holding something)."""
        for side in self.arms:
            h = cfg.ARM_HOME[side]
            self.pose(side, h["shoulder"], h["base"])

    def open_grippers(self):
        for g in self.grippers.values():
            g.open()

    def cleanup(self):
        for g in self.grippers.values():
            g.cleanup()
