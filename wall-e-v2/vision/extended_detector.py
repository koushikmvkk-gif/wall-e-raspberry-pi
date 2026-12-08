"""
Extended-vocabulary detector (YOLO-World) for things YOLOv8n/COCO does not know: pencil, stairs, ...
It is loaded lazily (a background thread preloads it at start-up) and is only run on demand
(when you ask "can you see ...?" or "pick up ..."), so it does not slow down the robot.

One-time setup (needs internet):  pip install ultralytics   then run:  python3 test_see.py
The first run downloads yolov8s-worldv2.pt and the CLIP text model; afterwards it works offline.
"""
import logging
import threading

import config as cfg

logger = logging.getLogger(__name__)


class ExtendedDetector:
    def __init__(self, model=None, conf=None, classes=None):
        self.model_name = model or cfg.EXTENDED_MODEL
        self.conf = cfg.EXTENDED_CONF if conf is None else conf
        self.default_classes = list(classes or cfg.EXTENDED_CLASSES)
        self.model = None
        self.failed = False
        self._classes = None
        self._lock = threading.RLock()

    def load(self):
        """Load once. Returns True if the detector is usable."""
        with self._lock:
            if self.model is not None:
                return True
            if self.failed:
                return False
            try:
                from ultralytics import YOLOWorld
                self.model = YOLOWorld(self.model_name)
                self._set(self.default_classes)
                logger.info(f"Extended detector ready ({self.model_name}, {len(self.default_classes)} classes)")
            except Exception as e:
                logger.error(f"Extended detector unavailable: {e}")
                self.failed = True
                self.model = None
            return self.model is not None

    def _set(self, classes):
        if classes != self._classes:
            self.model.set_classes(list(classes))
            self._classes = list(classes)

    def detect(self, frame, only=None):
        """List of {"label","conf","box"}. `only` = look for that single label."""
        if not self.load():
            return []
        classes = [only] if only else self.default_classes
        with self._lock:
            try:
                self._set(classes)
                res = self.model.predict(frame, imgsz=cfg.EXTENDED_IMGSZ, conf=self.conf, verbose=False)[0]
            except Exception as e:
                logger.error(f"Extended detection error: {e}")
                return []
            out = []
            for b in res.boxes:
                x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
                out.append({"label": res.names[int(b.cls)], "conf": float(b.conf), "box": (x1, y1, x2, y2)})
            return out
