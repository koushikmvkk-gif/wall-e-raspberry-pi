"""
Test the N20 grippers (L298N on the ESP32 arm unit).  Keep fingers clear!
  python3 test_gripper.py            test both grippers
  python3 test_gripper.py left       test one
Calibrate in config.py:
  - clockwise must CLOSE (grip). If it opens when it should close -> GRIPPER_INVERT[side] = True
  - does not open / close fully      -> GRIP_OPEN_SEC / GRIP_CLOSE_SEC
  - too weak / too violent           -> GRIP_DUTY
  - object slips after closing       -> raise GRIP_HOLD_DUTY (motor gets hot -> lower it)
"""
import sys
import time

import config as cfg
from hardware.motion_unit import build_motion

motion = build_motion()
sides = [sys.argv[1]] if len(sys.argv) > 1 else list(motion.grippers)
try:
    for side in sides:
        g = motion.grippers[side]
        print(f"{side}: opening...")
        g.open()
        time.sleep(0.5)
        input(f"{side}: press Enter to CLOSE (keep fingers clear)...")
        g.close()
        time.sleep(1.5)
        print(f"{side}: opening again...")
        g.open()
    print("Gripper test complete")
finally:
    motion.close()
