"""
WALL-E perception v2
  Camera          : Picamera2 thread (Camera Module 3, front)
  UsbCamera       : USB webcam thread (hand camera)
  ObjectDetector  : YOLOv8n (COCO), thread-safe
  FaceRecognizer  : YuNet + SFace with SEVERAL samples per person, stored in faces/face_db.npz
  Perception      : background face/object detection + on-demand scan of BOTH cameras
Place in ~/wall-e/vision/ (with an empty __init__.py next to it).
"""
import os
import time
import threading
import logging
from collections import Counter

import cv2
import numpy as np

import config as cfg
from vision.labels import is_coco

logger = logging.getLogger(__name__)

MODELS = cfg.MODELS_DIR
FACES_DIR = cfg.FACES_DIR
IMG_EXT = (".jpg", ".jpeg", ".png")


def safe_name(name):
    s = "".join(c for c in (name or "").lower() if c.isalnum() or c in "-_")
    return s or "friend"


# ---------------------------------------------------------------- cameras
class Camera:
    """Threaded Picamera2 grabber. read() returns the latest BGR frame."""

    def __init__(self, size=(640, 480)):
        from picamera2 import Picamera2
        self.cam = Picamera2()
        self.cam.configure(self.cam.create_video_configuration(
            main={"size": size, "format": "RGB888"}))
        self.cam.start()
        time.sleep(1.5)
        self._frame = None
        self._lock = threading.Lock()
        self._running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self._running:
            frame = self.cam.capture_array()
            with self._lock:
                self._frame = frame

    def read(self):
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def stop(self):
        self._running = False
        time.sleep(0.1)
        self.cam.stop()


class UsbCamera:
    """
    Threaded USB webcam grabber with AUTO-RECONNECT (shared by the picker and the scene scan).
    If the camera stops giving frames (loose cable, USB power dip) it is closed and reopened,
    and it also re-scans /dev/video* if the device number changed.  read() returns None while it is down.
    """

    def __init__(self, index=0, size=(640, 480)):
        self.index, self.size = index, size
        self.cap = None
        self._frame = None
        self._ts = 0.0
        self.reconnects = 0
        self._lock = threading.Lock()
        self._running = True
        if not self._open():
            raise RuntimeError(f"USB camera {index} not available (run: v4l2-ctl --list-devices)")
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        time.sleep(0.5)

    def _try(self, idx):
        cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap.release()
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))   # compressed = much less USB bandwidth
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        cap.set(cv2.CAP_PROP_FPS, getattr(cfg, 'USB_CAM_FPS', 15))     # lower fps = less USB load = fewer drop-outs
        ok, _ = cap.read()
        if not ok:
            cap.release()
            return None
        return cap

    def _open(self):
        import glob
        nodes = [int(p.replace("/dev/video", "")) for p in sorted(glob.glob("/dev/video*"))
                 if p.replace("/dev/video", "").isdigit()]
        for idx in [self.index] + [n for n in nodes if n != self.index]:
            cap = self._try(idx)
            if cap is not None:
                if idx != self.index:
                    logger.warning(f"USB camera found at /dev/video{idx} (configured {self.index})")
                self.cap, self.index = cap, idx
                return True
        return False

    def _loop(self):
        fails = 0
        while self._running:
            ok, frame = (self.cap.read() if self.cap is not None else (False, None))
            if ok:
                fails = 0
                with self._lock:
                    self._frame, self._ts = frame, time.time()
                continue
            fails += 1
            time.sleep(0.05)
            if fails >= 20:                      # ~1 s without a frame: reconnect
                logger.warning("USB camera lost - reconnecting")
                with self._lock:
                    self._frame = None
                try:
                    if self.cap is not None:
                        self.cap.release()
                except Exception:
                    pass
                self.cap = None
                while self._running and not self._open():
                    time.sleep(1.0)
                self.reconnects += 1
                fails = 0
                logger.info("USB camera back")

    def alive(self, max_age=1.5):
        return self._frame is not None and time.time() - self._ts < max_age

    def read(self):
        with self._lock:
            if self._frame is None or time.time() - self._ts > 2.0:
                return None                      # stale picture = camera is down
            return self._frame.copy()

    def stop(self):
        self._running = False
        self._thread.join(timeout=1.5)
        if self.cap is not None:
            self.cap.release()


# ---------------------------------------------------------------- objects
class ObjectDetector:
    def __init__(self, model="yolov8n.pt", imgsz=320, conf=0.45):
        from ultralytics import YOLO
        self.model = YOLO(model)
        self.imgsz = imgsz
        self.conf = conf
        self._lock = threading.Lock()      # background thread + on-demand scans share the model

    def detect(self, frame):
        with self._lock:
            res = self.model.predict(frame, imgsz=self.imgsz, conf=self.conf, verbose=False)[0]
            out = []
            for b in res.boxes:
                x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
                out.append({"label": res.names[int(b.cls)],
                            "conf": float(b.conf),
                            "box": (x1, y1, x2, y2)})
            return out


# ---------------------------------------------------------------- faces
class FaceRecognizer:
    """
    YuNet (detect) + SFace (recognise). Each person has SEVERAL embeddings (different angles / light).
    Database file: faces/face_db.npz   (name -> N x 128 array).  Build it with train_faces.py.
    Temporary identities (names starting with "_") live in memory only (used by "follow me").
    """

    def __init__(self, faces_dir=FACES_DIR, db_path=None, threshold=0.363):
        os.makedirs(faces_dir, exist_ok=True)
        self.faces_dir = faces_dir
        self.db_path = db_path or os.path.join(faces_dir, "face_db.npz")
        self.threshold = threshold
        self.detector = cv2.FaceDetectorYN.create(
            os.path.join(MODELS, "face_detection_yunet_2023mar.onnx"), "", (640, 480), 0.7)
        self.recognizer = cv2.FaceRecognizerSF.create(
            os.path.join(MODELS, "face_recognition_sface_2021dec.onnx"), "")
        self.known = {}
        self.temp = {}
        self._lock = threading.RLock()
        self.load()

    # ---- low level
    def _detect(self, frame):
        self.detector.setInputSize((frame.shape[1], frame.shape[0]))
        _, faces = self.detector.detect(frame)
        return [] if faces is None else faces

    def _embed(self, frame, face):
        return self.recognizer.feature(self.recognizer.alignCrop(frame, face))

    @staticmethod
    def _unit(a):
        a = np.asarray(a, dtype=np.float32).reshape(-1, 128)
        return a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)

    # ---- database
    def load(self):
        with self._lock:
            db = {}
            if os.path.exists(self.db_path):
                try:
                    data = np.load(self.db_path)
                    db = {k: data[k].astype(np.float32).reshape(-1, 128) for k in data.files}
                except Exception as e:
                    logger.error(f"Face database unreadable ({e}); rebuilding from photos")
            if not db:
                db = self.scan_photos()
                if db:
                    self.known = db
                    self.save()
            self.known = db
            logger.info("Known faces: " + ", ".join(f"{n}({len(e)})" for n, e in db.items()))

    def scan_photos(self):
        """Build embeddings from faces/<name>/*.jpg and faces/<name>.jpg."""
        db = {}
        for entry in sorted(os.listdir(self.faces_dir)):
            path = os.path.join(self.faces_dir, entry)
            if os.path.isdir(path):
                name = safe_name(entry)
                imgs = [os.path.join(path, f) for f in sorted(os.listdir(path)) if f.lower().endswith(IMG_EXT)]
            elif entry.lower().endswith(IMG_EXT):
                name = safe_name(os.path.splitext(entry)[0])
                imgs = [path]
            else:
                continue
            embs = []
            for p in imgs:
                img = cv2.imread(p)
                if img is None:
                    continue
                faces = self._detect(img)
                if len(faces):
                    best = max(faces, key=lambda f: f[2] * f[3])
                    embs.append(self._embed(img, best).reshape(-1))
            if embs:
                db.setdefault(name, [])
                db[name].extend(embs)
        return {n: np.vstack(e).astype(np.float32) for n, e in db.items()}

    def rebuild(self):
        with self._lock:
            self.known = self.scan_photos()
            self.save()
            return {n: len(e) for n, e in self.known.items()}

    def save(self):
        with self._lock:
            tmp = self.db_path + ".tmp.npz"
            np.savez(tmp, **self.known)
            os.replace(tmp, self.db_path)

    def names(self):
        with self._lock:
            return sorted(self.known)

    def all_names(self):
        with self._lock:
            return sorted(set(self.known) | set(self.temp))

    def remove(self, name):
        name = safe_name(name)
        with self._lock:
            ok = self.known.pop(name, None) is not None
            if ok:
                self.save()
            import shutil
            folder = os.path.join(self.faces_dir, name)
            if os.path.isdir(folder):               # photos too, otherwise "build" would bring the person back
                shutil.rmtree(folder, ignore_errors=True)
                ok = True
            for ext in IMG_EXT:
                f = folder + ext
                if os.path.isfile(f):
                    os.remove(f)
                    ok = True
            return ok

    # ---- recognition
    def recognize(self, frame):
        """-> [{"name", "box", "score"}]  (name = "unknown" if nobody matches)."""
        results = []
        with self._lock:
            people = list(self.known.items()) + list(self.temp.items())
            units = [(n, self._unit(e)) for n, e in people]
            for face in self._detect(frame):
                x, y, w, h = face[:4].astype(int)
                f = self._unit(self._embed(frame, face))[0]
                name, best, top = "unknown", 0.0, 0.0
                for n, e in units:
                    score = float(np.max(e @ f))
                    top = max(top, score)                      # best similarity even when below the threshold
                    if score > best and score > self.threshold:
                        name, best = n, score
                results.append({"name": name, "box": (x, y, x + w, y + h), "score": best, "sim": top})
        return results

    def enroll_samples(self, name, frames, persist=True):
        """
        Add the face found in each frame to `name` (needs ONE clearly largest face per frame).
        persist=False keeps it in memory only. Returns the number of samples accepted.
        """
        name = safe_name(name) if persist else name
        embs, good_frames = [], []
        with self._lock:
            for frame in frames:
                if frame is None:
                    continue
                faces = self._detect(frame)
                if not len(faces):
                    continue
                faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
                if len(faces) > 1 and faces[0][2] * faces[0][3] < 1.6 * faces[1][2] * faces[1][3]:
                    continue                      # two similar-sized faces: ambiguous, skip
                if faces[0][14] < 0.8:
                    continue                      # weak detection
                embs.append(self._embed(frame, faces[0]).reshape(-1))
                good_frames.append(frame)
            if not embs:
                return 0
            arr = np.vstack(embs).astype(np.float32)
            if persist:
                old = self.known.get(name)
                merged = arr if old is None else np.vstack([old, arr])
                self.known[name] = merged[-40:]    # keep the 40 newest samples
                folder = os.path.join(self.faces_dir, name)
                os.makedirs(folder, exist_ok=True)
                stamp = int(time.time())
                for i, fr in enumerate(good_frames[:6]):
                    cv2.imwrite(os.path.join(folder, f"{stamp}_{i}.jpg"), fr)
                self.save()
            else:
                self.temp[name] = arr
            return len(embs)


# ---------------------------------------------------------------- perception
class Perception:
    """Background detection on the V3 camera + on-demand scans of both cameras."""

    def __init__(self, camera, objects=None, faces=None, usb_cam=None, extended=None,
                 obj_period=0.5, face_period=1.0):
        self.camera = camera
        self.usb = usb_cam
        self.objects = objects
        self.faces = faces
        self.extended = extended
        self.obj_period = obj_period
        self.face_period = face_period
        self.detections = []
        self.people = []
        self.faces_ts = 0.0       # time of the last face pass (even if no face found)
        self.objects_ts = 0.0
        self.frame_size = (640, 480)
        self._lock = threading.Lock()
        self._running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def set_rates(self, obj_period=None, face_period=None):
        if obj_period is not None:
            self.obj_period = obj_period
        if face_period is not None:
            self.face_period = face_period

    def _loop(self):
        last_obj = last_face = 0.0
        while self._running:
            frame = self.camera.read()
            if frame is None:
                time.sleep(0.05)
                continue
            now = time.time()
            ran = False
            try:
                if self.faces and now - last_face >= self.face_period:
                    ppl = self.faces.recognize(frame)
                    with self._lock:
                        self.people = ppl
                        self.frame_size = (frame.shape[1], frame.shape[0])
                        self.faces_ts = time.time()
                    last_face = now
                    ran = True
                if self.objects and now - last_obj >= self.obj_period:
                    det = self.objects.detect(frame)
                    with self._lock:
                        self.detections = det
                        self.frame_size = (frame.shape[1], frame.shape[0])
                        self.objects_ts = time.time()
                    last_obj = now
                    ran = True
            except Exception as e:
                logger.error(f"Perception error: {e}")
            if not ran:
                time.sleep(0.02)

    # ---- quick queries (cached, V3 camera) ---------------------------------
    def summary(self):
        with self._lock:
            det, ppl = list(self.detections), list(self.people)
        parts = []
        if det:
            counts = Counter(d["label"] for d in det)
            parts.append("Objects: " + ", ".join(f"{n} {l}" for l, n in counts.items()))
        names = [p["name"] for p in ppl if not p["name"].startswith("_")]
        if names:
            parts.append("Faces: " + ", ".join(names))
        return ". ".join(parts) if parts else "Nothing noticeable in view"

    def snapshot_people(self):
        with self._lock:
            return list(self.people)

    def known_people(self, max_age=None):
        with self._lock:
            if max_age is not None and time.time() - self.faces_ts > max_age:
                return []
            return [p["name"] for p in self.people if p["name"] != "unknown" and not p["name"].startswith("_")]

    def face_target(self, only_known=False, name=None):
        """
        Face to follow -> dict or None.  x_off -1..+1, y_off -1..+1, size = face width / frame width.
        name given -> only that person (strict).  Otherwise prefers a recognised face, then the biggest.
        """
        with self._lock:
            ppl = list(self.people)
            w, h = self.frame_size
            ts = self.faces_ts
        if name:
            pool = [p for p in ppl if p["name"] == name]
        else:
            known = [p for p in ppl if p["name"] != "unknown" and not p["name"].startswith("_")]
            if only_known and not known:
                return None
            pool = known or ppl
        if not pool:
            return None
        p = max(pool, key=lambda q: q["box"][2] - q["box"][0])
        x1, y1, x2, y2 = p["box"]
        return {
            "name": p["name"],
            "x_off": ((x1 + x2) / 2 - w / 2) / (w / 2),
            "y_off": ((y1 + y2) / 2 - h / 2) / (h / 2),
            "size": (x2 - x1) / w,
            "ts": ts,
        }

    def follow_face(self, name, ref=None, gate=0.45):
        """
        Track the LOCKED person. -> (target dict or None, confirmed)
          confirmed=True  : the recogniser named this face `name`
          confirmed=False : the recogniser said "unknown" for a face right where the target just was. Recognition flickers
                            (head turn, light, motion blur), so the face is still tracked as the same person.
        ref = (x_off, size) of the target in the previous picture. A face named as ANOTHER registered person is never used.
        """
        with self._lock:
            ppl = list(self.people)
            w, h = self.frame_size
            ts = self.faces_ts

        def pack(p, confirmed):
            x1, y1, x2, y2 = p["box"]
            return {"name": name, "x_off": ((x1 + x2) / 2 - w / 2) / (w / 2),
                    "y_off": ((y1 + y2) / 2 - h / 2) / (h / 2), "size": (x2 - x1) / w, "ts": ts}, confirmed

        named = [p for p in ppl if p["name"] == name]
        if named:
            return pack(max(named, key=lambda q: q["box"][2] - q["box"][0]), True)
        if ref is None:
            return None, False
        best, best_dx = None, gate
        for p in ppl:
            if p["name"] != "unknown":
                continue
            x1, y1, x2, y2 = p["box"]
            x_off = ((x1 + x2) / 2 - w / 2) / (w / 2)
            size = (x2 - x1) / w
            ratio = size / ref[1] if ref[1] > 0 else 1.0
            dx = abs(x_off - ref[0])
            if 0.5 <= ratio <= 2.0 and dx < best_dx:
                best, best_dx = p, dx
        return (pack(best, False) if best else (None, False))

    def person_target(self, near_x=None, max_age=1.5):
        """
        Person detected by YOLO (works when the face is turned away).
        -> (x_off, box_height_ratio) or None. With near_x it picks the person closest to that position.
        """
        with self._lock:
            persons = [d for d in self.detections if d["label"] == "person"]
            w, h = self.frame_size
            fresh = time.time() - self.objects_ts <= max_age
        if not persons or not fresh:
            return None
        cands = []
        for d in persons:
            x1, y1, x2, y2 = d["box"]
            cands.append((((x1 + x2) / 2 - w / 2) / (w / 2), (y2 - y1) / h, (x2 - x1) * (y2 - y1)))
        if near_x is None:
            best = max(cands, key=lambda c: c[2])
        else:
            best = min(cands, key=lambda c: abs(c[0] - near_x))
            if abs(best[0] - near_x) > 0.6:
                return None
        return best[0], best[1]

    # ---- on-demand work (both cameras) -------------------------------------
    def cameras(self):
        cams = {"V3 camera": self.camera}
        if self.usb is not None:
            cams["USB camera"] = self.usb
        return cams

    def detect_label(self, frame, label):
        """Best box (x1, y1, x2, y2) of `label` in `frame`, or None."""
        cands = []
        if is_coco(label) and self.objects:
            cands = [d for d in self.objects.detect(frame) if d["label"] == label]
        elif self.extended:
            cands = self.extended.detect(frame, only=label)
        elif self.objects:
            cands = [d for d in self.objects.detect(frame) if d["label"] == label]
        if not cands:
            return None
        best = max(cands, key=lambda d: (d["box"][2] - d["box"][0]) * (d["box"][3] - d["box"][1]))
        return best["box"]

    def scan_scene(self, include_extended=True):
        """
        Fresh look through BOTH cameras.
        -> {"names": set, "unknown": int, "objects": Counter(label -> count), "cameras": [names used]}
        """
        out = {"names": set(), "unknown": 0, "objects": Counter(), "cameras": []}
        for cam_name, cam in self.cameras().items():
            frame = cam.read()
            if frame is None:
                continue
            out["cameras"].append(cam_name)
            unknown = 0
            if self.faces:
                for p in self.faces.recognize(frame):
                    if p["name"] == "unknown":
                        unknown += 1
                    elif not p["name"].startswith("_"):
                        out["names"].add(p["name"])
            counts = Counter()
            if self.objects:
                for d in self.objects.detect(frame):
                    counts[d["label"]] += 1
            if include_extended and self.extended:
                for d in self.extended.detect(frame):
                    counts[d["label"]] += 1
            for k, v in counts.items():
                out["objects"][k] = max(out["objects"][k], v)
            out["unknown"] = max(out["unknown"], unknown)
        return out

    def stop(self):
        self._running = False
