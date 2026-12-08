"""
Calibrate the automatic pick-up.
  python3 test_pick.py look pencil     NO MOVEMENT: prints what both cameras measure for that object
                                       (x_off, height ratio, bottom edge) so you can set PICK_NEAR_Y / GRASP_BOX_RATIO
  python3 test_pick.py pick pencil     real pick-up (wheels on the floor, clear space, kill switch in reach!)
  python3 test_pick.py pick cup box    pick the cup and put it in the "box" place
"""
import sys
import threading
import time

import config as cfg
from vision.labels import canonical
from vision.perception import Camera, UsbCamera, ObjectDetector, Perception
from vision.extended_detector import ExtendedDetector

mode = sys.argv[1] if len(sys.argv) > 1 else "look"
label = canonical(sys.argv[2]) if len(sys.argv) > 2 else "cup"
place = sys.argv[3] if len(sys.argv) > 3 else None

cam = Camera(size=cfg.CAMERA_SIZE)
usb = UsbCamera(cfg.USB_CAM_INDEX, cfg.USB_CAM_SIZE) if cfg.USB_CAM_ENABLED else None
objects = ObjectDetector(cfg.YOLO_MODEL, cfg.YOLO_IMGSZ, cfg.YOLO_CONF)
ext = ExtendedDetector()
ext.load()
perc = Perception(cam, objects, None, usb_cam=usb, extended=ext, obj_period=5)

try:
    if mode == "look":
        print(f"Looking for '{label}'. Ctrl+C to quit.")
        while True:
            for name, c in perc.cameras().items():
                f = c.read()
                if f is None:
                    continue
                box = perc.detect_label(f, label)
                if box is None:
                    print(f"{name:>11}: not seen")
                else:
                    h, w = f.shape[:2]
                    x1, y1, x2, y2 = box
                    print(f"{name:>11}: x_off={((x1 + x2) / 2 - w / 2) / (w / 2):+.2f}  "
                          f"height={(y2 - y1) / h:.2f}  bottom={y2 / h:.2f}")
            time.sleep(0.5)
    else:
        from hardware.motor_bts7960 import MotorController
        from sensors.ultrasonic import ObstacleDetector
        from hardware.servo_control import ArmController
        from hardware.motion_unit import build_motion
        from hardware.pick_place import AutoPicker
        motor = MotorController(cfg.MOTOR_PORT, cfg.MOTOR_BAUD)
        sensors = ObstacleDetector()
        motion = build_motion()
        arms = ArmController(motion.pwm, motion.grippers)
        abort = threading.Event()
        picker = AutoPicker(motor, sensors, perc, usb, arms, abort)
        input(f"About to pick '{label}'. Clear space around the robot, then press Enter (Ctrl+C aborts)...")
        ok = picker.pick(label, place)
        print("RESULT:", "picked it" if ok else f"failed - {picker.reason}")
        if ok and not place:
            input("Holding the object. Press Enter to release it...")
            picker.place(None)
        motor.disconnect()
        motion.close()
        sensors.cleanup()
except KeyboardInterrupt:
    pass
finally:
    perc.stop()
    cam.stop()
    if usb:
        usb.stop()
