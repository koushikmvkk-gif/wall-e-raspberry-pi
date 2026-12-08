"""
STEP 1: bring up the USB webcam and see it detect objects. No motors, arm or gripper are touched.

  python3 test_usbcam.py                  auto: opens a window if a screen is attached, otherwise starts a web viewer
  python3 test_usbcam.py pencil           highlight only that object (pencil etc. use the extended detector)
  python3 test_usbcam.py --stream         ALWAYS use the web viewer: open  http://<pi-ip>:8080  in a browser on your laptop/phone
  python3 test_usbcam.py --headless cup   no picture, only printed numbers
  python3 test_usbcam.py --snap           save one picture to usb_snapshot.jpg and exit (view it with scp / VS Code)

Prints a status line every 2 s (frames per second, camera alive, reconnects) so you can see if the camera drops.
Find the Pi's IP with:  hostname -I
x_off: -1 = object at the left edge, 0 = centred, +1 = right edge
"""
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

import config as cfg
from vision.labels import canonical, is_coco
from vision.perception import UsbCamera, ObjectDetector
from vision.extended_detector import ExtendedDetector

args = [a for a in sys.argv[1:] if not a.startswith("--")]
flags = {a for a in sys.argv[1:] if a.startswith("--")}
label = canonical(" ".join(args)) if args else None
has_screen = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
stream = "--stream" in flags or (not has_screen and "--headless" not in flags and "--snap" not in flags)
window = has_screen and not stream and "--headless" not in flags and "--snap" not in flags

cam = UsbCamera(cfg.USB_CAM_INDEX, cfg.USB_CAM_SIZE)
print(f"USB camera opened at /dev/video{cam.index}")

if "--snap" in flags:
    time.sleep(1)
    f = cam.read()
    cv2.imwrite("usb_snapshot.jpg", f) if f is not None else print("no frame received")
    print("saved usb_snapshot.jpg" if f is not None else "FAILED")
    cam.stop()
    sys.exit(0)

objects = ObjectDetector(cfg.YOLO_MODEL, cfg.YOLO_IMGSZ, cfg.YOLO_CONF)
ext = None
if label and not is_coco(label):
    ext = ExtendedDetector()
    print("Loading extended detector (first run downloads a model)...", "ready" if ext.load() else "NOT available")

latest = {"jpg": None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    if latest["jpg"]:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + latest["jpg"] + b"\r\n")
                    time.sleep(0.1)
            except Exception:
                return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<body style='background:#111;margin:0'><img src='/stream' style='width:100%;max-width:960px'></body>")


if stream:
    srv = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("Web viewer: open  http://<pi-ip>:8080  in a browser on the same network  (hostname -I shows the IP)")
if window:
    print("Window mode: press q in the window to quit")
print("Ctrl+C to quit.")

frames, t_fps, last_print = 0, time.time(), 0
try:
    while True:
        frame = cam.read()
        if frame is None:
            if time.time() - t_fps > 2:
                print(f"NO FRAMES - camera down, reconnecting (reconnects so far: {cam.reconnects})")
                t_fps = time.time()
            time.sleep(0.1)
            continue
        dets = ext.detect(frame, only=label) if ext else objects.detect(frame)
        if label:
            dets = [d for d in dets if d["label"] == label]
        h, w = frame.shape[:2]
        for d in dets:
            x1, y1, x2, y2 = d["box"]
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
            cv2.putText(frame, f"{d['label']} {d['conf']:.2f}", (x1, max(15, y1 - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            if time.time() - last_print > 1:
                last_print = time.time()
                print(f"  {d['label']:>12} conf={d['conf']:.2f} x_off={((x1 + x2) / 2 - w / 2) / (w / 2):+.2f} "
                      f"height={(y2 - y1) / h:.2f} bottom={y2 / h:.2f}")
        cv2.line(frame, (w // 2, 0), (w // 2, h), (255, 255, 0), 1)
        if stream:
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if ok:
                latest["jpg"] = jpg.tobytes()
        if window:
            cv2.imshow("WALL-E USB camera", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
        frames += 1
        if time.time() - t_fps >= 2:
            print(f"[camera OK] {frames / (time.time() - t_fps):.1f} fps, reconnects={cam.reconnects}, "
                  f"objects in view={len(dets)}")
            frames, t_fps = 0, time.time()
except KeyboardInterrupt:
    pass
finally:
    cam.stop()
    if window:
        cv2.destroyAllWindows()
