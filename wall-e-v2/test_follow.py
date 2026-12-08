"""
Tune follow-me WITHOUT moving the robot.
Shows the wheel command the robot WOULD send for your face position (and for your body if the face is turned away).
  python3 test_follow.py            follow whoever is biggest in view
  python3 test_follow.py koushik    follow only that saved person
Press Ctrl+C to quit.
  x_off : -1 (left edge) .. 0 (centre) .. +1 (right edge)      size : face width / frame width
"""
import sys
import time

import config as cfg
from vision.perception import Camera, ObjectDetector, FaceRecognizer, Perception
from vision.follow_logic import face_state, person_state, follow_drive

name = sys.argv[1].lower() if len(sys.argv) > 1 else None
cam = Camera(size=cfg.CAMERA_SIZE)
faces = FaceRecognizer(cfg.FACES_DIR, cfg.FACE_DB, cfg.FACE_MATCH_THRESHOLD)
objects = ObjectDetector(cfg.YOLO_MODEL, cfg.YOLO_IMGSZ, cfg.YOLO_CONF)
perc = Perception(cam, objects, faces, face_period=cfg.FOLLOW_FACE_RATE, obj_period=cfg.FOLLOW_OBJECT_PERIOD)
print("Move around in front of the camera (also try turning your back). Ctrl+C to quit.\n")
last_ts, last_x = 0.0, 0.0
try:
    while True:
        if perc.faces_ts <= last_ts:
            time.sleep(0.02)
            continue
        last_ts = perc.faces_ts
        t = perc.face_target(name=name)
        if t is not None:
            x, src = t["x_off"], "face"
            state, gap = face_state(t["size"], cfg)
            info = f"{t['name']:>10} size={t['size']:.3f}"
            last_x = x
        else:
            body = perc.person_target(near_x=last_x)
            if body is None:
                print("nobody seen  -> would STOP and SEARCH")
                continue
            x, src = body[0], "body"
            state, gap = person_state(body[1], cfg)
            info = f"{'(body)':>10} h={body[1]:.2f}"
        left, right = follow_drive(x, state, gap, cfg)
        print(f"{src:>4} {info} x_off={x:+.2f} {state:>4} -> M {left} {right}")
except KeyboardInterrupt:
    pass
finally:
    perc.stop()
    cam.stop()
