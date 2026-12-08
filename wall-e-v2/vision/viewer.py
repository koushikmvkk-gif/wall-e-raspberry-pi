"""
Live camera view for follow-me.
  - The web viewer is ALWAYS on: open http://<pi-ip>:PORT in any browser on the same network.
  - If the program has a screen (DISPLAY is set: monitor / VNC desktop) a window pops up as well.
It draws: face boxes + names (the person being followed is green), the centre line and "centred" band,
and a status panel (mode, who, wheel command). Closing the window does NOT stop following; say "stop".
"""
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

logger = logging.getLogger(__name__)

PAGE = (b"<title>WALL-E camera</title><body style='background:#111;margin:0;text-align:center'>"
        b"<img src='/stream' style='width:100%;max-width:960px'></body>")


class FollowViewer:
    def __init__(self, perception, cfg, title="WALL-E follow me"):
        self.perc, self.cfg, self.title = perception, cfg, title
        self.status = {"mode": "STARTING", "target": "", "cmd": ""}
        self.has_screen = bool(os.environ.get("DISPLAY"))      # OpenCV windows need X11/XWayland (DISPLAY)
        self._running = False
        self._jpg = None
        self._server = None
        self._last_pump = 0.0
        self._window_ok = False

    # ------------------------------------------------------------------ drawing
    def render(self):
        frame = self.perc.camera.read()
        if frame is None:
            return None
        h, w = frame.shape[:2]
        dead = self.cfg.FOLLOW_CENTER_DEADZONE
        cx = w // 2
        overlay = frame.copy()
        cv2.rectangle(overlay, (int(cx - dead * cx), 0), (int(cx + dead * cx), h), (255, 255, 0), -1)
        frame = cv2.addWeighted(overlay, 0.12, frame, 0.88, 0)          # shaded "centred" band
        cv2.line(frame, (cx, 0), (cx, h), (255, 255, 0), 1)
        target = self.status.get("target", "")
        for p in self.perc.snapshot_people():
            x1, y1, x2, y2 = p["box"]
            is_target = target and p["name"] == target
            col = (0, 255, 0) if is_target else (0, 165, 255)
            cv2.rectangle(frame, (x1, y1), (x2, y2), col, 2)
            label = "you" if p["name"].startswith("_") else p["name"]
            cv2.putText(frame, label, (x1, max(18, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, 2)
        mode = self.status.get("mode", "")
        mcol = {"FOLLOWING": (0, 255, 0), "BODY": (0, 255, 255), "SEARCHING": (0, 0, 255), "WAITING FOR YOU": (0, 0, 255)}.get(mode, (255, 255, 255))
        cv2.rectangle(frame, (0, 0), (w, 58), (0, 0, 0), -1)
        cv2.putText(frame, f"{mode}   target: {target.lstrip('_') or '-'}", (8, 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, mcol, 2)
        cv2.putText(frame, f"wheels: {self.status.get('cmd', '')}    say 'stop' to end",
                    (8, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
        return frame

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        """Starts the web page (always, port FOLLOW_VIEW_PORT). The local window is drawn by pump(), on the caller's thread."""
        self._running = True
        self._last_pump = 0.0
        self._window_ok = self.has_screen
        try:
            viewer = self

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_GET(self):
                    if self.path == "/stream":
                        self.send_response(200)
                        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                        self.end_headers()
                        try:
                            while viewer._running:
                                if viewer._jpg:
                                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                                                     + viewer._jpg + b"\r\n")
                                time.sleep(0.1)
                        except Exception:
                            pass
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(PAGE)

            port = getattr(self.cfg, "FOLLOW_VIEW_PORT", 8080)
            self._server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
            msg = f"Camera view in a browser: http://<pi-ip>:{port}  (run: hostname -I)"
            logger.info(msg)
            print(msg)
        except Exception as e:
            logger.error(f"Web viewer failed: {e}")
        if self.has_screen:
            print("Camera window: opening on the Pi screen")
        else:
            print("No DISPLAY found (SSH / Wayland-only session): no window on the Pi. Use the browser address above, "
                  "or run  export DISPLAY=:0  before starting to get a window on the Pi's own screen.")

    def pump(self):
        """Call this OFTEN from the follow loop (about every 20-50 ms). Draws the frame, updates the web page,
        and shows the window. It runs on the caller's thread because OpenCV windows only work reliably on the main thread."""
        now = time.time()
        if not self._running or now - self._last_pump < 0.06:
            return
        self._last_pump = now
        try:
            frame = self.render()
            if frame is None:
                return
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if ok:
                self._jpg = jpg.tobytes()
            if self._window_ok:
                try:
                    cv2.imshow(self.title, frame)
                    cv2.waitKey(1)
                except Exception as e:
                    logger.error(f"Window unavailable ({e}); use the browser view instead")
                    self._window_ok = False
        except Exception as e:
            logger.error(f"Viewer error: {e}")

    def stop(self):
        self._running = False
        if self.has_screen and self._window_ok:
            try:
                cv2.destroyWindow(self.title)
                cv2.waitKey(1)
            except Exception:
                pass
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
