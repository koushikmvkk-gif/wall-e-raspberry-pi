"""
WALL-E v2: Main Control Loop for Raspberry Pi 5
Quiet by default: it only follows commands. It speaks only to answer "can you see ...?" questions,
to say "Hi <name>" when it sees someone it knows (or when told "say hi"), and to report temperature on request.

Run from the venv: python3 wall_e_main.py
"""
import os
import re
import time
import logging
import sys
import threading

import config as cfg

os.makedirs(os.path.dirname(cfg.LOG_FILE), exist_ok=True)
logging.basicConfig(
    level=getattr(logging, cfg.LOG_LEVEL, logging.INFO),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.FileHandler(cfg.LOG_FILE), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

try:                                           # microphone by NAME: the number changes when other USB devices are connected
    from hardware.audio_devices import resolve_mic
    resolve_mic(cfg)
except Exception as _e:
    logger.warning(f"Microphone lookup skipped: {_e}")

from hardware.motor_bts7960 import MotorController
from ai.speech import SpeechRecognition, TextToSpeech, BluetoothAudioManager, is_valid_mac
from ai.voice_command_parser import VoiceCommandParser
from ai.assistant import ChatLLM, Assistant
from vision.labels import canonical
from vision.follow_logic import face_state, person_state, follow_drive
from vision.viewer import FollowViewer

try:
    from sensors.ultrasonic import ObstacleDetector
except Exception as e:
    logger.error(f"Ultrasonic module unavailable: {e}")
    ObstacleDetector = None

try:
    from vision.perception import Camera, UsbCamera, ObjectDetector, FaceRecognizer, Perception
    VISION_AVAILABLE = True
except Exception as e:
    logger.error(f"Vision modules unavailable: {e}")
    VISION_AVAILABLE = False

try:
    from vision.extended_detector import ExtendedDetector
except Exception as e:
    logger.error(f"Extended detector unavailable: {e}")
    ExtendedDetector = None

try:
    from hardware.face_display import FaceDisplay
    from hardware.servo_control import NeckController, ArmController
    from hardware.motion_unit import build_motion
    from hardware.gestures import Gestures
    from hardware.pick_place import AutoPicker
    EXTRAS_AVAILABLE = True
except Exception as e:
    logger.error(f"Extra modules unavailable: {e}")
    EXTRAS_AVAILABLE = False

try:
    from remote.telegram_bot import TelegramBridge, telegram_configured
    from remote.commands import CommandCenter, KEYBOARD, MENU
    from remote.console import TerminalConsole
    from remote import netinfo
    REMOTE_AVAILABLE = True
except Exception as e:
    logger.error(f"Telegram / terminal remote unavailable: {e}")
    REMOTE_AVAILABLE = False

try:
    from monitoring.env_sensors import EnvSensors
    from monitoring.security import SafetyMonitor
    MONITORING_AVAILABLE = True
except Exception as e:
    logger.error(f"Sensor / alert monitoring unavailable: {e}")
    MONITORING_AVAILABLE = False

TEMP_FOLLOW_NAME = "_master"       # in-memory identity used when you say "follow me" and nobody knows your face
NAME_STOPWORDS = {"a", "an", "the", "my", "your", "not", "wrong", "so", "also", "just", "here", "there",
                  "it", "that", "what", "who", "good", "fine", "ok", "okay", "right", "left", "sure"}


class WallE:
    def __init__(self):
        logger.info("=" * 60)
        logger.info("WALL-E v2 (quiet mode) - Starting Up...")
        logger.info("=" * 60)

        # ---- DORMANT until activated (terminal "activate" or Telegram /activate)
        self.activated = bool(cfg.START_ACTIVATED)
        self.remote_mode = False                # True when follow / explore was started from Telegram or the terminal
        self.enrolling = False
        self.bridge = self.commands = self.safety = None
        self._started = time.time()
        if REMOTE_AVAILABLE and telegram_configured():
            try:
                self.bridge = TelegramBridge(cfg.TELEGRAM_BOT_TOKEN, cfg.TELEGRAM_CHAT_ID)
                self.bridge.keyboard = KEYBOARD
                self.bridge.commands_menu = MENU
                self.bridge.send_lazy(self._online_message, html_mode=True, ttl=600)   # sent as soon as WiFi is up
            except Exception as e:
                logger.error(f"Telegram init failed: {e}")
        elif cfg.TELEGRAM_ENABLED:
            logger.warning("Telegram is not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in config.py "
                           "(python3 test_telegram.py helps)")

        # ---- Hardware
        try:
            self.motor = MotorController(port=cfg.MOTOR_PORT, baud=cfg.MOTOR_BAUD)
        except Exception as e:
            logger.error(f"Motor init failed: {e}")
            self.motor = None

        self.sensors = None
        if ObstacleDetector:
            try:
                self.sensors = ObstacleDetector()
            except Exception as e:
                logger.error(f"Sensor init failed: {e}")

        # ---- Bluetooth speaker
        self.bluetooth_manager = None
        if cfg.BLUETOOTH_ENABLED and is_valid_mac(cfg.BLUETOOTH_SPEAKER_MAC):
            try:
                self.bluetooth_manager = BluetoothAudioManager(cfg.BLUETOOTH_SPEAKER_MAC)
            except Exception as e:
                logger.error(f"Bluetooth init failed: {e}")

        # ---- Voice
        self.tts = TextToSpeech(bluetooth_manager=self.bluetooth_manager)
        self.sr = SpeechRecognition()
        self.parser = VoiceCommandParser()

        # ---- State shared by the threads
        self.running = True
        self.current_mode = 'idle'
        self.is_moving = False
        self.busy = False                       # True during pick-up / introductions (no greetings then)
        self.abort = threading.Event()          # set by "stop" while a long action runs
        self._speaking = threading.Event()
        self.last_speak_end = 0.0
        self.last_activity = time.time()
        self.greeted = {}
        self.follow_target = None
        self._move_token = 0
        self._shutdown_done = False
        self._stop_token = None
        self._stop_thread = None
        self.observations = []
        self.last_action = None

        # ---- Face, neck, arms (2 servos + N20 gripper each), environment (all optional)
        self.face = self.neck = self.arms = self.env = self.picker = self.motion = self.gestures = None
        if EXTRAS_AVAILABLE:
            if cfg.FACE_ENABLED:
                self.face = FaceDisplay(cfg.FACE_PORT, cfg.FACE_BAUD)
            try:
                # arm + neck servos (PCA9685) and the N20 grippers (L298N) sit on the external ESP32 motion unit
                self.motion = build_motion()
                self.neck = NeckController(self.motion.pwm) if getattr(cfg, "NECK_ENABLED", True) else None
                self.arms = ArmController(self.motion.pwm, self.motion.grippers)
                self.gestures = Gestures(self.arms, self.motion.pwm, self.abort)
            except Exception as e:
                logger.error(f"Arm / neck motion unit init failed: {e}")
                print("\n*** ARM UNIT NOT CONNECTED - arm, neck and gestures are disabled. Run:  python3 test_arm_link.py ***\n")

        # ---- Temperature / humidity (DHT22) + air quality / gas (MQ-2)
        if cfg.ENV_ENABLED and MONITORING_AVAILABLE:
            try:
                self.env = EnvSensors()
                self.env.on_info = self.notify
                self.env.start()
            except Exception as e:
                logger.error(f"Environment sensors init failed: {e}")
        elif EXTRAS_AVAILABLE:
            try:
                from sensors.environment import EnvironmentMonitor      # the old monitor (ENV_ENABLED = False)
                self.env = EnvironmentMonitor()
                self.env.start()
            except Exception as e:
                logger.error(f"Environment init failed: {e}")

        # ---- Vision (V3 camera + USB webcam)
        self.camera = self.usb = self.faces = self.perception = self.extended = None
        if VISION_AVAILABLE:
            try:
                self.camera = Camera(size=cfg.CAMERA_SIZE)
                if cfg.USB_CAM_ENABLED:
                    try:
                        self.usb = UsbCamera(cfg.USB_CAM_INDEX, cfg.USB_CAM_SIZE)
                    except Exception as e:
                        logger.warning(f"USB camera unavailable: {e}")
                self.faces = FaceRecognizer(cfg.FACES_DIR, cfg.FACE_DB, cfg.FACE_MATCH_THRESHOLD)
                objects = ObjectDetector(cfg.YOLO_MODEL, cfg.YOLO_IMGSZ, cfg.YOLO_CONF)
                if cfg.EXTENDED_DETECTOR_ENABLED and ExtendedDetector:
                    self.extended = ExtendedDetector()
                    threading.Thread(target=self.extended.load, daemon=True).start()
                self.perception = Perception(self.camera, objects, self.faces, usb_cam=self.usb,
                                             extended=self.extended,
                                             obj_period=cfg.OBJECT_PERIOD, face_period=cfg.FACE_PERIOD)
            except Exception as e:
                logger.error(f"Vision init failed: {e}")
                for cam in (self.camera, self.usb):
                    try:
                        if cam:
                            cam.stop()
                    except Exception:
                        pass
                self.camera = self.usb = self.faces = self.perception = self.extended = None

        if self.perception and self.arms:
            self.picker = AutoPicker(self.motor, self.sensors, self.perception, self.usb, self.arms, self.abort)

        # ---- Assistant (vision questions; chat only if enabled)
        llm = ChatLLM(model=cfg.LLM_MODEL, base_url=cfg.OLLAMA_URL) if cfg.CHAT_ENABLED else None
        self.assistant = Assistant(llm, perception=self.perception, camera=self.camera, faces=self.faces,
                                   motor=self.motor, chat_enabled=cfg.CHAT_ENABLED)

        self._add_hooks()
        threading.Thread(target=self._greeter_loop, daemon=True).start()

        # ---- alarms (unknown face + harmful gas), Telegram commands, terminal commands
        if MONITORING_AVAILABLE:
            try:
                self.safety = SafetyMonitor(env=self.env, perception=self.perception, camera=self.camera,
                                            faces=self.faces, notify_text=self.notify, notify_photo=self.notify_photo,
                                            suppressed=lambda: self.enrolling)
                self.safety.is_active = lambda: self.activated
                self.safety.start()
            except Exception as e:
                logger.error(f"Safety monitor init failed: {e}")
        if REMOTE_AVAILABLE:
            self.commands = CommandCenter(self)
            if self.bridge:
                self.bridge.start_polling(self.commands.handle)
            if sys.stdin and sys.stdin.isatty():
                TerminalConsole(self.commands).start()
        if self.face and not self.activated:
            self.face.set("SLEEPY")
        logger.info("WALL-E is ready - " + ("ACTIVE." if self.activated else "DORMANT: type 'activate' here or send /activate in Telegram."))
        self.notify(self._ready_message())

    # ------------------------------------------------------------------ activation, Telegram helpers
    def notify(self, text):
        """Message to my phone (Telegram). Silent if Telegram is not set up."""
        if self.bridge:
            self.bridge.send_text(text)

    def notify_photo(self, jpg, caption=""):
        if self.bridge:
            self.bridge.send_photo(jpg, caption)

    def _remote_done(self, text):
        if self.remote_mode:
            self.remote_mode = False
            self.notify("⏹ " + text)

    def activate(self, source="terminal"):
        """Wake up: start listening and accept movement / gesture commands. -> False if already active."""
        if self.activated:
            return False
        self.abort.clear()
        self.activated = True
        self.last_activity = time.time()
        logger.info(f"ACTIVATED ({source})")
        if self.face:
            self.face.set("HAPPY")
            threading.Timer(2.0, self._face_idle).start()
        return True

    def deactivate(self):
        """Back to dormant: stop everything, stop listening. Sensors, alerts and Telegram keep running."""
        logger.info("DEACTIVATED")
        self.activated = False
        self.emergency_stop()
        if self.face:
            self.face.set("SLEEPY")

    def emergency_stop(self):
        """Stop NOW: motors, current action, follow / explore mode. Safe to call from any thread."""
        self.abort.set()
        self.is_moving = False
        self._move_token += 1
        if self.current_mode in ('follow_master', 'explore'):
            self.current_mode = 'idle'
        if self.motor:
            self.motor.stop()

    def _online_message(self):
        info = netinfo.get_info()
        net = netinfo.format_info(info, html=True, show_password=cfg.SEND_WIFI_PASSWORD)
        state = ("✅ ACTIVE" if self.activated else
                 "😴 NOT activated - send /activate here, or type <code>activate</code> in the Pi terminal")
        return f"🤖 <b>WALL-E is ONLINE</b> (just powered on)\n{net}\nStatus: {state}"

    def _hw(self, ok):
        return "✅" if ok else "❌"

    def _ready_message(self):
        lines = ["🔧 Start-up finished.",
                 f"{self._hw(self.motor)} wheels  {self._hw(self.sensors)} obstacle sensors  "
                 f"{self._hw(self.camera)} front camera  {self._hw(self.usb)} hand camera",
                 f"{self._hw(self.motion)} arm unit  {self._hw(self.face)} face display  "
                 f"{self._hw(self.env)} temp/air sensors  {self._hw(self.safety)} alarms"]
        if self.env:
            lines.append(self.env.report())
        lines.append("Send /help for the commands." if self.activated else "Send /activate to wake me up, /help for the commands.")
        return "\n".join(lines)

    def status_text(self):
        up = int(time.time() - self._started)
        lines = [("✅ ACTIVE" if self.activated else "😴 DORMANT (not activated)") +
                 f" · mode: {self.current_mode}" + (" · BUSY" if self.busy else "") + f" · up {up // 3600}h {up % 3600 // 60}m",
                 f"Hardware: {self._hw(self.motor)} wheels {self._hw(self.camera)} front cam {self._hw(self.usb)} hand cam "
                 f"{self._hw(self.motion)} arms {self._hw(self.sensors)} ultrasonic"]
        if self.safety:
            lines.append(self.safety.status_text())
        if self.env:
            lines.append(self.env.report())
        if self.perception:
            lines.append("Camera sees: " + self.perception.summary())
        return "\n".join(lines)

    # ------------------------------------------------------------------ speech / face plumbing
    def _add_hooks(self):
        """Face follows what the robot does; the robot never listens to its own voice."""
        raw_speak, raw_listen = self.tts.speak, self.sr.listen
        self._raw_listen = raw_listen

        def speak(text):
            self._speaking.set()
            if self.face:
                self.face.set("SPEAKING")
            try:
                raw_speak(text)
            finally:
                self.last_speak_end = time.time()
                self._speaking.clear()
                if self.face:
                    self.face.set("NEUTRAL")

        def listen(*a, **kw):
            if self.face and time.time() - self.last_activity < 90:
                self.face.set("LISTENING")
            t0 = time.time()
            text = raw_listen(*a, **kw)
            if self._speaking.is_set() or self.last_speak_end >= t0:
                text = ""                       # that was WALL-E's own voice
            if text:
                self.last_activity = time.time()
                if self.face:
                    self.face.set("THINKING")
            elif self.face:
                self.face.set(self._idle_face())
            return text

        self.tts.speak, self.sr.listen = speak, listen

    def _listen_raw(self, duration=3):
        """Listening without face changes (used by the background 'stop' listener)."""
        t0 = time.time()
        text = self._raw_listen(duration=duration)
        if self._speaking.is_set() or self.last_speak_end >= t0:
            return ""
        return text

    def _idle_face(self):
        idle = time.time() - self.last_activity
        return "SLEEPY" if idle > 180 else ("DROWSY" if idle > 90 else "NEUTRAL")

    def _face_idle(self):
        if self.face:
            self.face.set(self._idle_face())

    def say(self, text, force=False):
        """Speak only when allowed. In quiet mode everything not forced is just logged."""
        if cfg.QUIET_MODE and not force:
            logger.info(f"(quiet) {text}")
            return
        self.tts.speak(text)

    def _signal_fail(self, why=""):
        """Silent 'I could not do that': the face turns sad for two seconds."""
        logger.warning(f"Could not do that: {why}")
        if cfg.TELEGRAM_NOTIFY_FAILURES:
            self.notify(f"⚠️ I could not do that: {why}")
        if self.face:
            self.face.set("SAD")
            threading.Timer(2.0, lambda: self.face.set(self._idle_face())).start()

    def _start_stop_listener(self):
        """Background thread: lets you say 'stop' during a long action (follow, explore, pick-up)."""
        self.abort.clear()
        token = object()
        self._stop_token = token

        def run():
            while self.running and self._stop_token is token:
                text = self._listen_raw(3)
                if self._stop_token is not token:
                    return
                if text and self.parser.parse(text)['action'] == 'stop':
                    logger.info("Stop heard")
                    self.abort.set()
                    if self.motor:
                        self.motor.stop()
                    return

        self._stop_thread = threading.Thread(target=run, daemon=True)
        self._stop_thread.start()

    def _end_stop_listener(self):
        self._stop_token = None
        if self._stop_thread:
            self._stop_thread.join(timeout=5)   # the microphone must be free before idle listens again
            self._stop_thread = None

    # ------------------------------------------------------------------ greeting
    def _greeter_loop(self):
        """Says 'Hi <name>' when a known face appears (idle mode only, once per GREET_COOLDOWN)."""
        while self.running:
            time.sleep(0.5)
            if (not self.activated or not cfg.GREET_ON_SEE or not self.perception or self.current_mode != 'idle'
                    or self.busy or self._speaking.is_set()):
                continue
            try:
                names = self.perception.known_people(max_age=2.0)
                now = time.time()
                new = [n for n in names if now - self.greeted.get(n, 0) > cfg.GREET_COOLDOWN]
                if new:
                    for n in new:
                        self.greeted[n] = now
                    self.greet(new)
            except Exception as e:
                logger.error(f"Greeter error: {e}")

    def greet(self, names=None, wave=False, word=None):
        """Say hello/hi to `names` (or whoever is in view). wave=True also waves the arm while speaking."""
        names = [n for n in (names or []) if n]
        if not names:
            names = self.perception.known_people(max_age=3.0) if self.perception else []
        who = " and ".join(n.replace("_", " ").capitalize() for n in names)
        if word:
            text = f"{word} {who}".strip() + ("" if who else "!")
        else:
            text = cfg.GREET_TEXT.format(name=who).strip() if who else "Hi!"
        wave_thread = None
        if wave and self.gestures:
            wave_thread = threading.Thread(target=self._run_gesture, args=(self.gestures.hello,), daemon=True)
            wave_thread.start()
        self.say(text, force=True)                       # speaks while the arm waves
        if wave_thread:
            wave_thread.join(timeout=60)
        self.last_activity = time.time()
        if self.face:
            self.face.set("HAPPY")
            time.sleep(1.5)
            self._face_idle()

    def _run_gesture(self, fn):
        self.busy = True
        try:
            fn()
        except Exception as e:
            logger.error(f"Gesture error: {e}")
        finally:
            self.busy = False

    def handshake(self):
        if not self.gestures:
            self._signal_fail("arm unit not available")
            return
        if self.face:
            self.face.set("HAPPY")
        self._run_gesture(self.gestures.handshake)
        self._face_idle()

    # ------------------------------------------------------------------ movement
    def _blocked(self, direction):
        if not self.sensors:
            return False
        d = self.sensors.sensors[direction].measure_distance(samples=2)
        return 0 < d < self.sensors.min_safe_distance

    def _watch_obstacles(self, direction, token):
        """Background thread: stop the motors if something is in the way of the current movement."""
        while self.is_moving and self.running and self._move_token == token:
            try:
                dist = self.sensors.sensors[direction].measure_distance(samples=2)
                if 0 < dist < self.sensors.min_safe_distance:
                    logger.warning(f"OBSTACLE ({direction})! Distance: {dist}cm")
                    if self.motor:
                        self.motor.stop()
                    self.is_moving = False
                    self.observations.append(f"Obstacle at {dist}cm")
                    self.say("Obstacle! Stopping.")
                    return
            except Exception as e:
                logger.error(f"Obstacle check error: {e}")
            time.sleep(0.2)

    def execute_movement_command(self, parsed_cmd):
        if not self.motor:
            logger.error("Motor not available")
            self._signal_fail("motors not connected")
            return
        action = parsed_cmd['action']
        if action == 'stop':
            self.motor.stop()
            self.is_moving = False
            return

        is_turn = action in ('left', 'right')
        speed = parsed_cmd['speed'] or (cfg.DEFAULT_TURN_SPEED if is_turn else cfg.DEFAULT_MOVE_SPEED)
        duration = parsed_cmd['duration'] or (cfg.DEFAULT_TURN_DURATION if is_turn else cfg.DEFAULT_MOVE_DURATION)
        logger.info(f"Executing: {action} for {duration}s at speed {speed}")

        watch = {'forward': 'front', 'backward': 'rear'}.get(action)
        if watch and self.sensors and self.sensors.is_obstacle(watch):
            self._signal_fail("something is in the way")
            return

        self._move_token += 1
        token = self._move_token
        self.is_moving = True
        if action == 'forward':
            self.motor.forward(speed)
        elif action == 'backward':
            self.motor.backward(speed)
        elif action == 'left':
            self.motor.turn_left(speed)
        elif action == 'right':
            self.motor.turn_right(speed)

        if watch and self.sensors:
            threading.Thread(target=self._watch_obstacles, args=(watch, token), daemon=True).start()

        end_time = time.time() + duration
        while time.time() < end_time and self.is_moving and self.running:
            time.sleep(0.05)
        self.motor.stop()
        self.is_moving = False

    # ------------------------------------------------------------------ commands
    def think_and_respond(self, command):
        """Vision questions (and chat only if enabled). Returns text to speak or None."""
        try:
            return self.assistant.handle(command)
        except Exception as e:
            logger.error(f"Assistant error: {e}")
            return None

    def process_command(self, command):
        if self.handle_extras(command):
            return
        parsed = self.parser.parse(command)
        if self.parser.is_valid_command(parsed):
            action = parsed['action']
            if action == 'explore':
                self.current_mode = 'explore'
            elif action == 'follow':
                self.follow_target = parsed.get('target')
                self.current_mode = 'follow_master'
            elif action == 'hi':
                word = "Hello" if "hello" in parsed['raw_command'] else "Hi"
                self.greet([parsed['target']] if parsed.get('target') else None, wave=True, word=word)
            elif action == 'handshake':
                self.handshake()
            else:
                self.last_action = action
                self.execute_movement_command(parsed)
            return
        reply = self.think_and_respond(command)
        if reply:
            self.say(reply, force=True)      # answers to "can you see ...?" / "who am I?"

    def handle_extras(self, command):
        """Gestures, moods, sensor questions, introductions, pick up / drop. True if handled."""
        t = command.lower()

        if self.neck and re.search(r"\b(nod|say yes)\b", t):
            self.neck.nod()
            return True
        if self.neck and re.search(r"\b(shake (your )?head|say no)\b", t):
            self.neck.shake()
            return True

        m = re.search(r"\b(?:look|be|feel)\s+(happy|sad|sleepy)\b", t)
        if m and self.face:
            self.face.set(m.group(1))
            time.sleep(3)
            return True

        if self.env and re.search(r"\b(temperature|humidity|how hot|how warm|air quality|gas level)\b", t):
            if cfg.SPEAK_ON_REQUEST:
                self.say(self.env.summary(), force=True)
            return True

        # introduce a person: "this is Priya", "meet Priya", "my name is Koushik", "call me Koushik"
        m = re.search(r"\b(?:my name is|call me|remember me as|this is|meet|his name is|her name is|"
                      r"their name is|introduce yourself to)\s+([a-z]+)\b", t)
        if m and m.group(1) not in NAME_STOPWORDS and len(m.group(1)) >= 2:
            self.introduce(m.group(1))
            return True

        # pick up
        m = re.search(
            r"\b(?:pick up\s+(?:the |a |an |that |this |my )?|(?:pick|grab|fetch)\s+(?:up\s+)?(?:the |a |an |that |this |my ))"
            r"([a-z ]+?)(?:\s+and\s+(?:put|place|drop|keep)\s+it\s+(?:in|on|at|into|onto)\s+(?:the\s+)?([a-z]+))?\s*$", t)
        if m:
            self.pick_up(canonical(m.group(1)), m.group(2))
            return True

        # drop / put down
        m = re.search(r"\b(?:drop it|let go|release(?: it)?|put it down|"
                      r"(?:put|place) it (?:in|on|at|into|onto) (?:the )?([a-z]+))\b", t)
        if m and self.picker:
            self.busy = True
            try:
                self.picker.place(m.group(1))
            finally:
                self.busy = False
            return True
        return False

    # ------------------------------------------------------------------ introduce / pick up
    def _wait_fresh_faces(self, last_ts, timeout=1.5):
        end = time.time() + timeout
        while time.time() < end and self.running and not self.abort.is_set():
            if self.perception.faces_ts > last_ts:
                return True
            time.sleep(0.02)
        return False

    def _face_person(self, timeout):
        """Turn the robot until the biggest face is centred in the V3 frame."""
        perc = self.perception
        direction = -1 if cfg.FOLLOW_INVERT_TURN else 1
        perc.set_rates(face_period=cfg.FOLLOW_FACE_RATE)
        last_ts, t0, ok = 0.0, time.time(), False
        try:
            while time.time() - t0 < timeout and self.running and not self.abort.is_set():
                if not self._wait_fresh_faces(last_ts):
                    continue
                last_ts = perc.faces_ts
                target = perc.face_target()
                if target is None:                       # nobody in view: scan by turning
                    if self.motor:
                        self.motor.turn_left(cfg.FOLLOW_TURN_MIN)
                        time.sleep(0.15)
                        self.motor.stop()
                    continue
                x_off = target['x_off']
                if abs(x_off) <= cfg.FOLLOW_CENTER_DEADZONE:
                    ok = True
                    break
                if self.motor:
                    mag = min(1.0, abs(x_off))
                    speed = int(cfg.FOLLOW_TURN_MIN + (cfg.FOLLOW_TURN_MAX - cfg.FOLLOW_TURN_MIN) * mag)
                    if x_off * direction < 0:
                        self.motor.turn_left(speed)
                    else:
                        self.motor.turn_right(speed)
                    time.sleep(0.08 + 0.12 * mag)
                    self.motor.stop()
        finally:
            if self.motor:
                self.motor.stop()
            perc.set_rates(face_period=cfg.FACE_PERIOD)
        return ok

    def introduce(self, name):
        """Turn toward the person, learn their face under `name`, then say hi."""
        if not (self.perception and self.faces and self.camera):
            self._signal_fail("no camera / face model")
            return
        self.busy = True
        self.enrolling = True                   # no unknown-face alarm while a new person is being learned
        self._start_stop_listener()
        try:
            if self.neck:
                self.neck.home()
            if not self._face_person(cfg.FACE_PERSON_TIMEOUT):
                self._signal_fail("could not find a face to look at")
                return
            if self.face:
                self.face.set("LISTENING")
            frames = []
            for _ in range(cfg.FACE_ENROLL_SAMPLES):
                frames.append(self.camera.read())
                time.sleep(cfg.FACE_ENROLL_INTERVAL)
            n = self.faces.enroll_samples(name, frames)
            logger.info(f"Learned {n} samples of {name}")
            if n >= 3:
                self.greeted[name.lower()] = time.time()
                self.greet([name])
            else:
                self._signal_fail("not enough clear face pictures")
        finally:
            self.enrolling = False
            self._end_stop_listener()
            self.busy = False
            self._face_idle()

    def pick_up(self, label, place):
        if not self.picker or not label:
            self._signal_fail("pick-up not available")
            return
        self.busy = True
        self._start_stop_listener()
        try:
            if self.face:
                self.face.set("THINKING")
            ok = self.picker.pick(label, place)
            if ok:
                if self.face:
                    self.face.set("HAPPY")
                    time.sleep(1.5)
            else:
                self._signal_fail(self.picker.reason)
        finally:
            self._end_stop_listener()
            if self.motor:
                self.motor.stop()
            self.busy = False
            self._face_idle()

    # ------------------------------------------------------------------ modes
    def mode_idle(self):
        logger.info("Listening for commands...")
        if self.motor:
            self.motor.stop()
        while self.current_mode == 'idle' and self.running and self.activated:
            command = self.sr.listen()
            if not command:
                continue
            logger.info(f"Heard: {command}")
            if not self.activated:
                break
            self.abort.clear()
            try:
                self.process_command(command)
            except Exception as e:
                logger.error(f"Command error: {e}")
                if self.motor:
                    self.motor.stop()
            self._face_idle()

    def mode_explore(self):
        logger.info("Exploring...")
        self._start_stop_listener()
        start_time = time.time()
        try:
            while self.current_mode == 'explore' and self.running and not self.abort.is_set():
                if time.time() - start_time > cfg.EXPLORATION_DURATION:
                    break
                if not self.sensors or not self.motor:
                    time.sleep(1)
                    continue
                distances = self.sensors.scan()
                if self.sensors.is_obstacle_ahead():
                    self.motor.soft_stop(0.3)
                    time.sleep(0.5)
                    free_dir = self.sensors.get_free_direction(distances)
                    if free_dir == 'right':
                        self.motor.turn_right(150)
                        time.sleep(0.8)
                    elif free_dir == 'left':
                        self.motor.turn_left(150)
                        time.sleep(0.8)
                    elif free_dir == 'rear':
                        self.motor.backward(150)
                        time.sleep(0.5)
                    else:
                        self.motor.stop()
                        self._signal_fail("stuck")
                        break
                else:
                    self.motor.forward(180)
                    time.sleep(1)
        finally:
            if self.motor:
                self.motor.stop()
            self._end_stop_listener()
            self.current_mode = 'idle'
            self._remote_done("Exploring ended.")

    def _bind_follow_target(self, requested):
        """
        Decide WHO to follow. Returns the identity name or None.
          "follow Koushik"  -> that registered person (searches for them if not in view yet)
          "follow me"       -> the FIRST registered person whose face appears. If two registered faces show
                               up in the very same picture, the closer (bigger) one wins. After that WALL-E
                               is locked on that one person and ignores everybody else.
        Strangers (unknown faces) are ignored when cfg.FOLLOW_REGISTERED_ONLY is True.
        """
        perc = self.perception
        if requested:
            requested = requested.lower()
            if requested in self.faces.all_names():
                return requested
            logger.warning(f"I do not know {requested}")
            return None
        if cfg.FOLLOW_REGISTERED_ONLY and not self.faces.names():
            logger.warning("Nobody is registered yet. Run:  python3 train_faces.py capture <name>")
            return None
        t0 = time.time()
        last_ts, warned = perc.faces_ts, False
        while time.time() - t0 < cfg.FOLLOW_BIND_TIMEOUT and self.running and not self.abort.is_set():
            time.sleep(0.05)
            v = getattr(self, "_viewer", None)
            if v:
                v.pump()                              # keep the camera window alive while waiting for a face
            ts = perc.faces_ts
            if ts <= last_ts:
                continue                              # wait for a FRESH face picture, never an old one
            last_ts = ts
            people = perc.snapshot_people()
            known = [p for p in people if p["name"] != "unknown" and not p["name"].startswith("_")]
            if known:
                first = max(known, key=lambda p: p["box"][2] - p["box"][0])
                logger.info(f"First registered face: {first['name']} - locking on")
                return first["name"]
            if not cfg.FOLLOW_REGISTERED_ONLY and people:
                frames = []
                for _ in range(4):                    # stranger accepted: remember the face for this session only
                    frames.append(self.camera.read())
                    time.sleep(0.15)
                if self.faces.enroll_samples(TEMP_FOLLOW_NAME, frames, persist=False):
                    return TEMP_FOLLOW_NAME
            elif people and not warned:
                logger.info("Face seen but not registered - waiting for a registered person")
                warned = True
        return None

    def mode_follow_master(self):
        """
        Follow ONE person, keeping them centred and at a safe distance (face width 9-18% of the frame).
          - drives and steers at the same time (smooth turns when you turn or walk off)
          - if your face is turned away it keeps following your body (YOLO person) for a while
          - if it loses you it just stops and waits (no search mode); it follows again as soon as you are back in view
        """
        if not self.perception or not self.motor or not self.faces:
            self._signal_fail("no camera / motors")
            self.current_mode = 'idle'
            return
        perc = self.perception
        self.busy = True
        perc.set_rates(obj_period=cfg.FOLLOW_OBJECT_PERIOD, face_period=cfg.FOLLOW_FACE_RATE)
        self._start_stop_listener()              # keeps listening the whole time: say "stop" to end
        if self.face:
            self.face.set("LISTENING")
        direction = -1 if cfg.FOLLOW_INVERT_TURN else 1
        moving = False
        viewer = None
        if cfg.FOLLOW_VIEW:
            viewer = FollowViewer(perc, cfg)
            viewer.start()
        self._viewer = viewer

        def nap(sec):                            # sleep, but keep the camera window alive
            end = time.time() + sec
            while time.time() < end:
                if viewer:
                    viewer.pump()
                time.sleep(0.02)

        def st(**kw):
            if viewer:
                viewer.status.update(kw)

        try:
            st(mode="LOOKING FOR YOU")
            name = self._bind_follow_target(self.follow_target)
            if name is None:
                self._signal_fail("no one to follow")
                return
            logger.info(f"Following: {name}")
            st(target=name)
            start = last_seen = last_named = time.time()
            last_ts, last_x, last_side, last_cmd = 0.0, 0.0, 0, 0.0
            ref = None                           # (x_off, size) of the locked person in the previous picture
            turn_rps0 = cfg.FOLLOW_TURN_RATE_GUESS / 130.0
            turn_rps = turn_rps0                 # learned: how far the picture moves per second of turning, per motor unit
            calibrated = False                   # first pulses are kept short until the real turn speed is measured
            cal = None                           # (x_off before, pulse seconds, speed) of the last pulse, waiting to be measured

            while self.current_mode == 'follow_master' and self.running and not self.abort.is_set():
                now = time.time()
                if viewer:
                    viewer.pump()                # draws the window on THIS (main) thread
                if cfg.FOLLOW_DURATION and now - start > cfg.FOLLOW_DURATION:
                    break
                ts = perc.faces_ts
                if ts <= last_ts:
                    # no fresh picture: never keep driving on an old command for long
                    if moving and now - last_cmd > cfg.FOLLOW_CMD_HOLD:
                        self.motor.stop()
                        moving = False
                    time.sleep(0.02)
                    continue
                last_ts = ts

                target, confirmed = perc.follow_face(name, ref)
                if target and not confirmed and now - last_named > cfg.FOLLOW_IDENTITY_GRACE:
                    target = None                    # "unknown" for too long: not safe to assume it is still you
                if target:
                    last_seen = now
                    if confirmed:
                        last_named = now
                    ref = (target['x_off'], target['size'])
                    if cal:                          # measure what the last turn pulse really did, learn the robot's turn speed
                        x0, d, sp = cal
                        cal = None
                        x1 = target['x_off']
                        moved = abs(x0) - abs(x1) if x0 * x1 > 0 else abs(x0) + abs(x1)
                        if moved > 0.02 and d >= 0.04:
                            turn_rps = 0.6 * turn_rps + 0.4 * min(max(moved / d / sp, 0.2 * turn_rps0), 5 * turn_rps0)
                            calibrated = True
                    x_off = last_x = target['x_off']
                    last_side = 1 if x_off > 0 else -1
                    state, gap = face_state(target['size'], cfg)
                else:
                    body = None
                    if now - last_seen < cfg.FOLLOW_PERSON_FALLBACK_SEC:
                        body = perc.person_target(near_x=last_x)      # face turned away: follow the body
                    if body:
                        x_off = last_x = body[0]
                        last_side = 1 if x_off > 0 else -1
                        state, gap = person_state(body[1], cfg)
                    else:
                        # lost: stop and wait (no search mode). Following restarts the moment you are seen again.
                        cal = None
                        if moving:
                            self.motor.stop()
                            moving = False
                        lost_for = now - last_seen
                        if not cfg.FOLLOW_SEARCH_ENABLED:
                            st(mode="WAITING FOR YOU", cmd="stopped - step back into view")
                            continue
                        st(mode="SEARCHING", cmd="turning toward where you went")
                        if lost_for > cfg.FOLLOW_SEARCH_DELAY:
                            flips = int((lost_for - cfg.FOLLOW_SEARCH_DELAY) // cfg.FOLLOW_SEARCH_FLIP_SEC)
                            side = (last_side or 1) * (1 if flips % 2 == 0 else -1) * direction
                            if side < 0:
                                self.motor.turn_left(cfg.FOLLOW_TURN_MIN)
                            else:
                                self.motor.turn_right(cfg.FOLLOW_TURN_MIN)
                            time.sleep(cfg.FOLLOW_SEARCH_PULSE)
                            self.motor.stop()
                        continue

                left, right = follow_drive(x_off, state, gap, cfg)
                st(mode="FOLLOWING" if target else "BODY", cmd=f"L {left}  R {right}  ({state})")
                if left > 0 and right > 0 and self._blocked('front'):
                    left = right = 0                  # something ahead: hold position (ESP32 also guards drops)
                elif left < 0 and right < 0 and self._blocked('rear'):
                    left = right = 0
                if left == 0 and right == 0:
                    if moving:
                        self.motor.stop()
                        moving = False
                elif cfg.FOLLOW_PULSE_TURN and left * right < 0:
                    # TURN ON THE SPOT = short pulse, stop, let the camera settle, then look again.
                    # (A continuous turn overshoots because the picture is always a little old -> left-right wobble.)
                    speed = abs(left)
                    dur = cfg.FOLLOW_PULSE_FRACTION * abs(x_off) / max(1e-6, turn_rps * speed)
                    dur = max(cfg.FOLLOW_PULSE_MIN, min(cfg.FOLLOW_PULSE_MAX if calibrated else 0.10, dur))
                    cal = (x_off, dur, speed)
                    self.motor.move(left, right)
                    nap(dur)
                    self.motor.stop()
                    moving = False
                    nap(cfg.FOLLOW_SETTLE_SEC)
                    last_ts = perc.faces_ts      # only trust pictures taken after we stood still
                    continue
                else:
                    self.motor.move(left, right)
                    moving, last_cmd = True, now
        finally:
            self.motor.stop()
            self._viewer = None
            if viewer:
                viewer.stop()
            perc.set_rates(obj_period=cfg.OBJECT_PERIOD, face_period=cfg.FACE_PERIOD)
            self._end_stop_listener()
            self.busy = False
            self.current_mode = 'idle'
            self._face_idle()
            self._remote_done("Follow mode ended.")

    # ------------------------------------------------------------------ main loop
    def run(self):
        while self.running:
            try:
                if not self.activated:                  # dormant: do nothing until activated
                    time.sleep(0.2)
                    continue
                if self.current_mode == 'idle':
                    self.mode_idle()
                elif self.current_mode == 'explore':
                    self.mode_explore()
                elif self.current_mode == 'follow_master':
                    self.mode_follow_master()
                else:
                    self.current_mode = 'idle'
                time.sleep(0.1)
            except KeyboardInterrupt:
                logger.info("Shutdown signal")
                self.shutdown()
            except Exception as e:
                logger.error(f"Main loop error: {e}")
                if self.motor:
                    self.motor.stop()
                self.current_mode = 'idle'

    def shutdown(self):
        if self._shutdown_done:
            return
        self._shutdown_done = True
        logger.info("WALL-E shutting down...")
        if self.bridge:
            self.bridge.send_now("🔌 WALL-E is shutting down (offline).")
            self.bridge.stop()
        if self.safety:
            self.safety.stop()
        self.running = False
        self.is_moving = False
        self.abort.set()
        if self.motor:
            self.motor.stop()
        if self.perception:
            self.perception.stop()
        for cam in (self.camera, self.usb):
            try:
                if cam:
                    cam.stop()
            except Exception:
                pass
        if self.env:
            self.env.stop()
        if self.neck:
            self.neck.home()
        if self.arms:
            self.arms.home()
        if self.motion:
            self.motion.close()
        if self.face:
            self.face.set("SLEEPY")
            self.face.close()
        if self.motor:
            self.motor.disconnect()
        if self.sensors:
            self.sensors.cleanup()
        if self.bluetooth_manager:
            self.bluetooth_manager.disconnect_bluetooth()
        logger.info("WALL-E offline")


if __name__ == "__main__":
    robot = WallE()
    try:
        robot.run()
    except KeyboardInterrupt:
        robot.shutdown()
