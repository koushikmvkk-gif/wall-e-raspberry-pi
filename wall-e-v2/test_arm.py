"""
Calibrate an arm (2 MG996R: base + shoulder, plus the N20 gripper) through the ESP32 arm unit. Wheels are NOT used.
Servos need their own 6 V supply; keep the arm area clear.
  python3 test_arm.py left        HOME -> READY -> REACH -> CARRY -> HOME, then closes/opens the gripper
  python3 test_arm.py right
Wrong pose?  edit ARM_HOME / ARM_READY / ARM_REACH / ARM_CARRY (if the hand goes UP when it should go DOWN, swap READY/REACH numbers) in config.py.
Base servo moves the wrong way when centring? set PICK_BASE_DIR = -1.
"""
import sys
import time

import config as cfg
from hardware.motion_unit import build_motion
from hardware.servo_control import ArmController

side = sys.argv[1] if len(sys.argv) > 1 else "left"
motion = build_motion()
arms = ArmController(motion.pwm, motion.grippers)
try:
    for name, p in (("HOME", cfg.ARM_HOME[side]), ("READY", cfg.ARM_READY), ("REACH", cfg.ARM_REACH),
                    ("CARRY", cfg.ARM_CARRY), ("HOME", cfg.ARM_HOME[side])):
        print("pose", name)
        arms.pose(side, p["shoulder"], p.get("base"), step=2, delay=0.02)
        time.sleep(1.0)
    for ang in (cfg.ARM_BASE_MIN + 10, cfg.ARM_BASE_MAX - 10, cfg.ARM_HOME[side]["base"]):
        print("base ->", ang)
        arms.arms[side]["base"].move(ang)
        time.sleep(0.5)
    input("Gripper test: press Enter to CLOSE (fingers clear)...")
    g = motion.grippers[side]
    g.close()
    time.sleep(1.5)
    g.open()
    print("Arm test complete")
finally:
    arms.home()
    motion.close()
