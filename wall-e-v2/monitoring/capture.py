"""Photo helpers: encode a camera frame to JPEG, save it in captures/, keep the folder tidy."""
import glob
import os
import time

import cv2

import config as cfg


def encode_jpeg(frame, quality=90):
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("could not encode the picture")
    return buf.tobytes()


def save_jpeg(jpg, prefix="photo"):
    folder = getattr(cfg, "CAPTURE_DIR", os.path.join(cfg.BASE_DIR, "captures"))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}.jpg")
    with open(path, "wb") as f:
        f.write(jpg)
    keep = getattr(cfg, "CAPTURE_KEEP", 100)
    files = sorted(glob.glob(os.path.join(folder, "*.jpg")), key=os.path.getmtime)
    for old in files[:-keep] if keep else []:
        try:
            os.remove(old)
        except OSError:
            pass
    return path
