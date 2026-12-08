"""
Test "can you see ...?" through BOTH cameras (no movement, no speech).
  python3 test_see.py                 describe everything seen by the V3 camera and the USB webcam
  python3 test_see.py pencil          look for one thing (works for pencil, stairs, bench, book, a person's name ...)
The first run with the extended detector downloads yolov8s-worldv2.pt + CLIP (needs internet, once).
"""
import sys
import time

import config as cfg
from vision.perception import Camera, UsbCamera, ObjectDetector, FaceRecognizer, Perception
from vision.extended_detector import ExtendedDetector
from ai.assistant import Assistant

cam = Camera(size=cfg.CAMERA_SIZE)
try:
    usb = UsbCamera(cfg.USB_CAM_INDEX, cfg.USB_CAM_SIZE)
except Exception as e:
    print("USB camera not available:", e)
    usb = None
faces = FaceRecognizer(cfg.FACES_DIR, cfg.FACE_DB, cfg.FACE_MATCH_THRESHOLD)
objects = ObjectDetector(cfg.YOLO_MODEL, cfg.YOLO_IMGSZ, cfg.YOLO_CONF)
ext = ExtendedDetector()
print("Loading extended detector (first time can take a minute)...")
print("Extended detector:", "ready" if ext.load() else "NOT available (only COCO objects will work)")
perc = Perception(cam, objects, faces, usb_cam=usb, extended=ext)
bot = Assistant(None, perception=perc, camera=cam, faces=faces)
time.sleep(2)
try:
    question = (f"can you see {' '.join(sys.argv[1:])}" if len(sys.argv) > 1 else "what do you see")
    print("Q:", question)
    t0 = time.time()
    print("WALL-E:", bot.handle(question), f"({time.time() - t0:.1f}s)")
    print("Q: who am i")
    print("WALL-E:", bot.handle("who am i"))
finally:
    perc.stop()
    cam.stop()
    if usb:
        usb.stop()
