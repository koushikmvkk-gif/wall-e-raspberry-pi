"""
CommandCenter: ONE set of commands used by Telegram AND the terminal.

  Works while WALL-E is NOT activated (read-only / safe):  activate, status, stop, photo, temp, air, look, ip, alerts, calibrate, help
  Needs /activate first (moves, speaks or listens):         hi, handshake, follow, explore, forward/back/left/right, speak, pick, learn
  Anything else typed/sent as a normal sentence ("go left for 2 seconds", "follow me") is handled exactly like a voice command
  (only when activated).
"""
import logging
import re
import threading
import time

import config as cfg
from monitoring.capture import encode_jpeg, save_jpeg
from remote import netinfo

logger = logging.getLogger(__name__)

# reply-keyboard buttons (label -> command)
BUTTONS = {
    "✅ Activate": "activate", "😴 Deactivate": "deactivate",
    "👋 Hi": "hi", "🤝 Shake hand": "handshake",
    "🚶 Follow me": "follow", "🛑 STOP": "stop",
    "📷 Photo": "photo", "🌡 Temp & air": "temp",
    "ℹ️ Status": "status", "👀 What do you see": "look",
}
KEYBOARD = {"keyboard": [["✅ Activate", "😴 Deactivate"], ["👋 Hi", "🤝 Shake hand"], ["🚶 Follow me", "🛑 STOP"],
                         ["📷 Photo", "🌡 Temp & air"], ["ℹ️ Status", "👀 What do you see"]],
            "resize_keyboard": True, "is_persistent": True}
MENU = [("activate", "wake WALL-E up"), ("deactivate", "put WALL-E to sleep"), ("status", "what is WALL-E doing"),
        ("hi", "say hi and wave"), ("handshake", "shake hands"), ("follow", "follow me (or /follow name)"),
        ("stop", "STOP everything now"), ("photo", "take a picture (front|hand|both)"),
        ("temp", "temperature, humidity, air quality"), ("look", "what do you see"),
        ("forward", "drive forward (seconds)"), ("back", "drive backward (seconds)"),
        ("left", "turn left (seconds)"), ("right", "turn right (seconds)"),
        ("explore", "wander around"), ("pick", "pick up <object> [to <place>]"),
        ("speak", "say a sentence aloud"), ("learn", "learn the face in front of me: /learn name"),
        ("alerts", "alerts on|off"), ("calibrate", "calibrate the gas sensor in clean air"),
        ("ip", "WiFi name, password, IP"), ("help", "list of commands")]

HELP = """🤖 WALL-E remote control

Power
/activate – wake up (listen, move, gestures)
/deactivate – back to sleep (still watching sensors + camera alerts)
/status – what I am doing, sensors, hardware
/stop – STOP at once (works any time)

Actions (after /activate)
/hi – say hi and wave
/handshake – shake hands
/follow – follow me ( /follow priya = follow that person )
/explore – wander around, avoiding obstacles
/forward 2 · /back 2 · /left 1 · /right 1 – move (seconds)
/pick cup · /pick pencil to box – pick up an object
/speak hello everyone – say it aloud
/learn priya – learn the face in front of me
Any normal sentence works too ("go left for 2 seconds").

Anytime
/photo – picture from the front camera ( /photo hand · /photo both )
/temp – temperature, humidity, air quality
/look – what do you see
/alerts on|off – unknown-face + gas alerts
/calibrate – set the gas sensor's clean-air reference
/ip – WiFi name, password and IP address

I also message you by myself when I power on, if an UNKNOWN face appears (with a picture) and when HARMFUL GAS is detected."""


class CommandCenter:
    def __init__(self, robot):
        self.r = robot
        self._action_lock = threading.Lock()
        self._current = None
        t = self.table = {}
        for names, fn, needs in [
            (("start", "help", "commands"), self.c_help, False),
            (("activate", "wake", "on"), self.c_activate, False),
            (("deactivate", "sleep"), self.c_deactivate, False),
            (("status", "info"), self.c_status, False),
            (("stop", "halt", "freeze"), self.c_stop, False),
            (("photo", "picture", "pic", "capture", "snap", "selfie"), self.c_photo, False),
            (("temp", "temperature", "humidity", "env", "air", "gas", "airquality"), self.c_env, False),
            (("look", "see"), self.c_look, False),
            (("ip", "wifi", "network"), self.c_ip, False),
            (("alerts", "alarm"), self.c_alerts, False),
            (("calibrate",), self.c_calibrate, False),
            (("hi", "hello", "wave"), self.c_hi, True),
            (("handshake", "shake"), self.c_handshake, True),
            (("follow",), self.c_follow, True),
            (("explore", "wander"), self.c_explore, True),
            (("forward", "ahead"), lambda a, rp: self.c_move("forward", a, rp), True),
            (("back", "backward", "reverse"), lambda a, rp: self.c_move("backward", a, rp), True),
            (("left",), lambda a, rp: self.c_move("left", a, rp), True),
            (("right",), lambda a, rp: self.c_move("right", a, rp), True),
            (("speak",), self.c_speak, True),
            (("pick", "grab", "fetch"), self.c_pick, True),
            (("learn", "introduce"), self.c_learn, True),
        ]:
            for n in names:
                t[n] = (fn, needs)

    # ------------------------------------------------------------------ entry point
    def handle(self, text, reply):
        raw = (text or "").strip()
        if not raw:
            return
        raw = BUTTONS.get(raw, raw)
        slash = raw.startswith("/")
        body = raw[1:] if slash else raw
        first, _, args = body.partition(" ")
        cmd, args = first.split("@")[0].lower(), args.strip()
        entry = self.table.get(cmd)
        # plain words typed in the terminal ("stop", "activate") are commands; longer sentences are guessed below
        if entry is None or (not slash and len(body.split()) > 3 and cmd not in ("stop", "halt")):
            entry = None
            if slash:
                reply.text("Unknown command. Send /help for the list.")
                return
            guess = self._guess(raw.lower())
            if guess:
                cmd, args = guess
                entry = self.table[cmd]
        if entry is None:
            if not self.r.activated:
                reply.text("😴 I'm not activated. Send /activate first (or /help).")
                return
            self._run_action(f"'{raw[:30]}'", lambda: self.r.process_command(raw), reply)
            return
        fn, needs = entry
        if needs and not self.r.activated:
            reply.text("😴 I'm not activated yet. Send /activate first.")
            return
        try:
            fn(args, reply)
        except Exception as e:
            logger.exception(f"Command '{cmd}' failed")
            reply.text(f"❌ {cmd} failed: {e}")

    @staticmethod
    def _guess(t):
        if re.search(r"\b(photo|picture|pic|capture|snap|selfie)\b", t):
            return "photo", ("hand" if re.search(r"\b(hand|usb)\b", t) else "")
        if re.search(r"\b(temperature|humidity|how (hot|warm|cold)|air quality|gas level|smoke)\b", t):
            return "temp", ""
        if re.search(r"\b(wifi|wi-fi|ip address)\b", t):
            return "ip", ""
        if re.search(r"\bstatus\b", t):
            return "status", ""
        return None

    # ------------------------------------------------------------------ helpers
    def _run_action(self, name, fn, reply, done=None):
        """Run a blocking robot action in a worker thread (so /stop is always heard). One at a time."""
        if not self._action_lock.acquire(blocking=False):
            reply.text(f"⏳ Still busy with {self._current}. Send /stop first.")
            return

        def work():
            try:
                self.r.abort.clear()
                fn()
                if done:
                    reply.text(done)
            except Exception as e:
                logger.exception(f"Action {name} failed")
                reply.text(f"❌ {name} failed: {e}")
            finally:
                self._current = None
                self._action_lock.release()

        self._current = name
        threading.Thread(target=work, name="remote-action", daemon=True).start()

    def _mode_busy(self, reply):
        if self._action_lock.locked() or self.r.current_mode != "idle" or self.r.busy:
            reply.text(f"⏳ I'm busy ({self._current or self.r.current_mode}). Send /stop first.")
            return True
        return False

    # ------------------------------------------------------------------ power / info
    def c_help(self, args, reply):
        reply.text(HELP)

    def c_activate(self, args, reply):
        if self.r.activate("telegram/terminal"):
            reply.text("✅ Activated. I'm listening and ready for commands. /deactivate puts me back to sleep.")
        else:
            reply.text("I'm already activated.")

    def c_deactivate(self, args, reply):
        if self.r.activated:
            self.r.deactivate()
            reply.text("😴 Deactivated. I stopped moving and listening. Sensors, camera alerts and Telegram stay on.")
        else:
            reply.text("I'm already asleep.")

    def c_status(self, args, reply):
        reply.text(self.r.status_text())

    def c_stop(self, args, reply):
        self.r.emergency_stop()
        reply.text("🛑 STOPPED. Motors off, current action cancelled.")

    def c_ip(self, args, reply):
        info = netinfo.get_info()
        reply.text(netinfo.format_info(info, html=True, show_password=getattr(cfg, "SEND_WIFI_PASSWORD", True)), html=True)

    def c_alerts(self, args, reply):
        if not self.r.safety:
            reply.text("Alert monitor is not running.")
            return
        a = args.lower()
        if a in ("on", "off"):
            self.r.safety.set_enabled(a == "on")
        reply.text(("🔔 " if self.r.safety.enabled else "🔕 ") + self.r.safety.status_text())

    # ------------------------------------------------------------------ sensors / camera
    def c_env(self, args, reply):
        reply.text(self.r.env.report() if self.r.env else "Temperature / gas sensors are not running.")

    def c_calibrate(self, args, reply):
        if not self.r.env:
            reply.text("Sensors are not running.")
            return
        reply.text("🧪 Calibrating the gas sensor in the air around me (20 s). It must be CLEAN air...")

        def work():
            ok, msg = self.r.env.calibrate()
            reply.text(("✅ " if ok else "❌ ") + msg)
        threading.Thread(target=work, daemon=True).start()

    def c_photo(self, args, reply):
        which = args.lower().strip() or "front"
        shots = []
        if which in ("front", "v3", "both", "all") and self.r.camera:
            shots.append(("front camera", self.r.camera.read()))
        if which in ("hand", "usb", "both", "all") and self.r.usb:
            shots.append(("hand camera", self.r.usb.read()))
        if not shots:
            reply.text("No such camera. Use /photo front, /photo hand or /photo both.")
            return
        for label, frame in shots:
            if frame is None:
                reply.text(f"The {label} is not giving pictures right now.")
                continue
            jpg = encode_jpeg(frame)
            try:
                save_jpeg(jpg, "photo")
            except Exception:
                pass
            reply.photo(jpg, f"📷 {label} - {time.strftime('%H:%M:%S %d %b')}")

    def c_look(self, args, reply):
        if not self.r.perception:
            reply.text("No camera / vision available.")
            return
        self._run_action("look", lambda: reply.text("👀 " + (self.r.think_and_respond("what do you see") or
                                                           "I can't see anything I recognise.")), reply)

    # ------------------------------------------------------------------ actions (activated only)
    def c_hi(self, args, reply):
        self._run_action("hi", lambda: self.r.greet(None, wave=True, word="Hi"), reply, "👋 Done.")

    def c_handshake(self, args, reply):
        self._run_action("handshake", self.r.handshake, reply, "🤝 Done.")

    def c_follow(self, args, reply):
        if self._mode_busy(reply):
            return
        name = args.lower().strip()
        self.r.follow_target = None if name in ("", "me") else name
        self.r.remote_mode = True
        self.r.current_mode = "follow_master"
        reply.text("🚶 Follow mode starting (up to a few seconds). I'll lock on the first registered face I see "
                   f"(waits {cfg.FOLLOW_BIND_TIMEOUT} s). Send /stop to end.")

    def c_explore(self, args, reply):
        if self._mode_busy(reply):
            return
        self.r.remote_mode = True
        self.r.current_mode = "explore"
        reply.text(f"🧭 Exploring for up to {cfg.EXPLORATION_DURATION} s. Send /stop to end.")

    def c_move(self, direction, args, reply):
        m = re.search(r"\d+(?:\.\d+)?", args)
        secs = min(float(m.group()), cfg.MAX_COMMAND_DURATION) if m else 0
        parsed = {"action": direction, "duration": secs, "speed": None, "target": None, "raw_command": direction}
        self._run_action(direction, lambda: self.r.execute_movement_command(parsed), reply, f"✅ {direction} done.")

    def c_speak(self, args, reply):
        if not args:
            reply.text("Usage: /speak hello everyone")
            return
        self._run_action("speak", lambda: self.r.say(args, force=True), reply)

    def c_pick(self, args, reply):
        from vision.labels import canonical
        m = re.match(r"^(?:the |a |an |my )?(.+?)(?:\s+(?:to|in|on|into|onto)\s+(?:the\s+)?([a-z]+))?$", args.lower())
        if not m or not m.group(1):
            reply.text("Usage: /pick cup   or   /pick pencil to box")
            return
        label, place = canonical(m.group(1)), m.group(2)
        self._run_action("pick", lambda: self.r.pick_up(label, place), reply, f"✅ Finished the pick-up of '{label}'.")

    def c_learn(self, args, reply):
        name = re.sub(r"[^a-z]", "", args.lower().split(" ")[0]) if args else ""
        if len(name) < 2:
            reply.text("Usage: /learn priya   (stand in front of my camera)")
            return
        self._run_action("learn", lambda: self.r.introduce(name), reply, f"✅ Finished learning '{name}'.")
