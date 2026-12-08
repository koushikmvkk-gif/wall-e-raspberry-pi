"""
WALL-E N20 gripper (end effector) driven by an L298N H-bridge from the Pi GPIO.

L298N channel A (ENA, IN1, IN2) -> right gripper      channel B (ENB, IN3, IN4) -> left gripper
The N20 gear motor has NO position feedback, so open / close are TIMED moves (GRIP_*_SEC in config.py).
After closing, a low "hold" duty keeps the object from slipping (GRIP_HOLD_DUTY, 0 = motor off).
"""
import logging
import time

import RPi.GPIO as GPIO

import config as cfg

logger = logging.getLogger(__name__)


class N20Gripper:
    def __init__(self, name, en, in1, in2, invert=False, freq=None):
        self.name, self.en, self.in1, self.in2, self.invert = name, en, in1, in2, invert
        if GPIO.getmode() is None:
            GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in (in1, in2, en):
            GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
        self._pwm = GPIO.PWM(en, freq or cfg.GRIP_PWM_FREQ)
        self._pwm.start(0)
        self.state = "unknown"          # "open" | "closed" | "unknown"
        logger.info(f"N20 gripper '{name}' ready (EN={en}, IN1={in1}, IN2={in2})")

    def _drive(self, closing, duty):
        forward = (not closing) if self.invert else closing
        GPIO.output(self.in1, GPIO.HIGH if forward else GPIO.LOW)
        GPIO.output(self.in2, GPIO.LOW if forward else GPIO.HIGH)
        self._pwm.ChangeDutyCycle(max(0, min(100, duty)))

    def stop(self):
        self._pwm.ChangeDutyCycle(0)
        GPIO.output(self.in1, GPIO.LOW)
        GPIO.output(self.in2, GPIO.LOW)

    def close(self, seconds=None, duty=None, hold=None):
        seconds = cfg.GRIP_CLOSE_SEC if seconds is None else seconds
        duty = cfg.GRIP_DUTY if duty is None else duty
        hold = cfg.GRIP_HOLD_DUTY if hold is None else hold
        self._drive(True, duty)
        time.sleep(seconds)
        if hold > 0:
            self._drive(True, hold)       # keep squeezing gently
        else:
            self.stop()
        self.state = "closed"

    def open(self, seconds=None, duty=None):
        seconds = cfg.GRIP_OPEN_SEC if seconds is None else seconds
        duty = cfg.GRIP_DUTY if duty is None else duty
        self._drive(False, duty)
        time.sleep(seconds)
        self.stop()
        self.state = "open"

    def cleanup(self):
        try:
            self.stop()
            self._pwm.stop()
        except Exception:
            pass
