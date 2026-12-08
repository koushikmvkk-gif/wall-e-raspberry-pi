"""
Test the hello wave and the handshake on the arm unit.
  python3 test_gesture.py hello --dry       prints every pose it WOULD make (no hardware, safe: check angles first!)
  python3 test_gesture.py hello             wave
  python3 test_gesture.py handshake         handshake (holds 5 s)
Which servo is S1..S4?  -> config.GESTURE_SERVOS.   Initial pose S1 180, S2 180, S3 0, S4 180 -> config.GESTURE_INIT.
Start with the arm free to move and servo power OFF for the --dry check.
"""
import sys

import config as cfg

what = sys.argv[1] if len(sys.argv) > 1 else "hello"
if "--dry" in sys.argv:
    print("S1..S4 mapping:", cfg.GESTURE_SERVOS)
    print("initial        :", cfg.GESTURE_INIT)
    if what == "hello":
        for pose in cfg.HELLO_POSES:
            print("pose           :", pose)
        for i in range(cfg.HELLO_WAVES):
            for pose in cfg.HELLO_WAVE:
                print(f"wave {i + 1}/{cfg.HELLO_WAVES}      :", pose)
    else:
        print("handshake pose :", cfg.HANDSHAKE_POSE, f"hold {cfg.HANDSHAKE_HOLD_SEC}s")
    print("back to initial:", cfg.GESTURE_INIT)
    sys.exit(0)

from hardware.motion_unit import build_motion
from hardware.servo_control import ArmController
from hardware.gestures import Gestures

motion = build_motion()
arms = ArmController(motion.pwm, motion.grippers)
g = Gestures(arms, motion.pwm)
try:
    (g.hello if what == "hello" else g.handshake)()
    print("done")
finally:
    motion.close()
