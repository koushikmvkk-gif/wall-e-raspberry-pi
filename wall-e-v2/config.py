"""
WALL-E Configuration v2 for Raspberry Pi 5  (replaces the old config.py AND the config_additions block)
Every tunable setting lives here. Edit this file, not the other modules.
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- Behaviour (NEW)
QUIET_MODE = True            # True = WALL-E never speaks on its own. It only speaks:
                             #   (a) to answer "can you see ...?" / "what do you see?" / "who am I?"
                             #   (b) to say "Hi <name>" when it sees someone it knows, or when told "say hi"
                             #   (c) to answer temperature / air-quality questions (SPEAK_ON_REQUEST)
SPEAK_ON_REQUEST = True      # answer "what is the temperature / air quality" aloud
CHAT_ENABLED = False         # True = unknown sentences go to the Ollama chat model (answers aloud)
GREET_ON_SEE = True          # say "Hi <name>" when a known face appears
GREET_COOLDOWN = 300         # seconds before the same person is greeted again
GREET_TEXT = "Hi {name}"

# ---------------------------------------------------------------- Motors (ESP32 over USB serial)
MOTOR_PORT = "/dev/wall-e-motor"   # stable name from the udev rules
MOTOR_BAUD = 115200
MAX_MOTOR_SPEED = 255
DEFAULT_MOVE_SPEED = 150
DEFAULT_TURN_SPEED = 180
DEFAULT_MOVE_DURATION = 3          # seconds, when you don't say a duration
DEFAULT_TURN_DURATION = 1
MAX_COMMAND_DURATION = 10          # safety cap for spoken durations

# ---------------------------------------------------------------- Ultrasonic sensors (BCM pin numbers)
ULTRASONIC_MIN_SAFE_DISTANCE = 20  # cm
ULTRASONIC_MAX_RANGE = 400         # cm
SENSOR_PINS = {
    'front': {'trig': 17, 'echo': 27},
    'right': {'trig': 18, 'echo': 5},
    'left':  {'trig': 22, 'echo': 24},
    'rear':  {'trig': 23, 'echo': 25},
}

# ---------------------------------------------------------------- AI assistant (Ollama, only used if CHAT_ENABLED)
LLM_MODEL = "llama3.2:3b"          # lighter option: "qwen2.5:1.5b"
OLLAMA_URL = "http://localhost:11434"

# ---------------------------------------------------------------- Bluetooth speaker
BLUETOOTH_ENABLED = True
BLUETOOTH_SPEAKER_MAC = "XX:XX:XX:XX:XX:XX"   # <-- put your speaker MAC here
BLUETOOTH_SPEAKER_NAME = "WallE_Speaker"

# ---------------------------------------------------------------- Audio
TTS_RATE = 150
TTS_VOLUME = 0.9
AUDIO_DEVICE = 1                   # USB microphone device index (see test_mic.py)
AUDIO_DEVICE_NAME = ""             # BETTER: a word from the microphone's name, e.g. "USB PnP". The index is then found at every start,
                                   # even when other USB devices change the numbering (run python3 test_mic.py to see the names)
AUDIO_TIMEOUT = 5
STT_ENERGY_THRESHOLD = 4000

# ---------------------------------------------------------------- Vision: cameras
CAMERA_SIZE = (640, 480)           # Camera Module 3 (V3), front camera
USB_CAM_ENABLED = True             # USB webcam (on the left hand)
USB_CAM_INDEX = 0                  # find it with: v4l2-ctl --list-devices
USB_CAM_SIZE = (640, 480)

# ---------------------------------------------------------------- Vision: object detection
YOLO_MODEL = "yolov8n.pt"          # fast, 80 COCO classes (person, book, bench, cup, chair ...)
YOLO_IMGSZ = 320
YOLO_CONF = 0.45
OBJECT_PERIOD = 0.4                # seconds between object-detection runs
FACE_PERIOD = 1.0                  # seconds between face-recognition runs
MODELS_DIR = os.path.join(BASE_DIR, "models")
FACES_DIR = os.path.join(BASE_DIR, "faces")

# Extended vocabulary (things COCO does not know: pencil, stairs ...). Uses YOLO-World, run only
# when you ask "can you see ...?" or "pick up ...", on both cameras.
EXTENDED_DETECTOR_ENABLED = True
EXTENDED_MODEL = "yolov8s-worldv2.pt"
EXTENDED_CONF = 0.30
EXTENDED_IMGSZ = 416
EXTENDED_CLASSES = [
    "pencil", "pen", "marker", "eraser", "notebook", "stairs", "door", "window", "whiteboard",
    "ladder", "table lamp", "charger", "wallet", "keys", "eyeglasses", "headphones", "calculator",
    "stapler", "screwdriver", "plate", "shoe", "helmet", "water bottle", "box", "paper", "towel",
    "pillow", "plant pot", "trash can", "fan",
]

# ---------------------------------------------------------------- Face recognition / enrolment (NEW)
FACE_DB = os.path.join(FACES_DIR, "face_db.npz")   # embeddings built by train_faces.py
FACE_MATCH_THRESHOLD = 0.363       # SFace cosine threshold (higher = stricter)
FACE_ENROLL_SAMPLES = 8            # frames captured when you introduce someone by voice
FACE_ENROLL_INTERVAL = 0.4         # seconds between those frames
FACE_PERSON_TIMEOUT = 12           # seconds allowed to turn toward a person being introduced

# ---------------------------------------------------------------- Modes
EXPLORATION_DURATION = 60
FOLLOW_DURATION = 0                # 0 = follow until you say stop (a number = auto-stop after that many seconds)

# ---------------------------------------------------------------- Follow-me
FOLLOW_ONLY_KNOWN = False          # (kept for compatibility, follow now locks onto ONE person)
FOLLOW_REGISTERED_ONLY = True      # "follow me" locks onto the FIRST REGISTERED (trained) face that appears; strangers are ignored
FOLLOW_INVERT_TURN = False         # True if the robot turns the WRONG way
FOLLOW_CENTER_DEADZONE = 0.12      # face within +-12% of the frame centre counts as "centred"
FOLLOW_SPIN_THRESHOLD = 0.50       # error above this = turn on the spot instead of driving an arc
FOLLOW_TURN_MIN = 110              # motor speed for a small turn (must be enough to move your robot)
FOLLOW_TURN_MAX = 180              # motor speed when the person is near the frame edge
FOLLOW_DRIVE_SPEED = 130           # forward speed when only a little too far
FOLLOW_DRIVE_MAX = 190             # forward speed when far away
FOLLOW_FACE_FAR = 0.09             # face width / frame width below this  -> too far  -> drive forward
FOLLOW_FACE_NEAR = 0.18            # above this -> too close -> back up   (0.09..0.18 = safe band, ~0.7-1.4 m)
FOLLOW_FACE_RATE = 0.2             # seconds between face updates while following
FOLLOW_CMD_HOLD = 0.5              # a wheel command is held at most this long without a fresh picture
FOLLOW_OBJECT_PERIOD = 0.5         # person detection keeps running (used when your face is turned away)
FOLLOW_PERSON_FALLBACK_SEC = 12    # keep following your BODY this long after the face is lost
FOLLOW_PERSON_FAR_H = 0.55         # person box height / frame height below this -> far
FOLLOW_PERSON_NEAR_H = 0.90        # above this -> too close
FOLLOW_PULSE_TURN = True           # turn in short pulses and let the camera settle (stops the left-right wobble). False = old continuous turning
FOLLOW_PULSE_MIN = 0.04            # shortest turn pulse (s)
FOLLOW_PULSE_MAX = 0.30            # longest turn pulse (s)
FOLLOW_PULSE_FRACTION = 0.7        # each pulse aims to remove this fraction of the error (below 1 = never overshoots)
FOLLOW_TURN_RATE_GUESS = 1.5       # first guess: how fast the picture moves per second of turning at speed 130. WALL-E measures the real value and corrects it itself
FOLLOW_SETTLE_SEC = 0.35           # stand still this long after a pulse before looking again
FOLLOW_ARC_GAIN = 1.0              # steering strength while driving forward (lower = straighter, smoother)
FOLLOW_ARC_MAX = 0.5               # never let one wheel drop below (1 - this) x the other while arcing
FOLLOW_SEARCH_ENABLED = False      # False = NO search mode: when you are lost WALL-E just stops and waits, it never spins around looking
FOLLOW_IDENTITY_GRACE = 10         # seconds a face the recogniser calls "unknown" is still tracked as you (right where you were)
FOLLOW_SEARCH_DELAY = 0.8          # seconds without the person before searching
FOLLOW_SEARCH_PULSE = 0.2          # seconds of each search turn
FOLLOW_SEARCH_FLIP_SEC = 4         # while searching, reverse the turn direction every this many seconds (never gives up)
FOLLOW_VIEW = True                 # show the live camera view while following (window, or web page when no screen)
FOLLOW_VIEW_PORT = 8080            # web viewer port when there is no screen
FOLLOW_BIND_TIMEOUT = 15           # seconds WALL-E waits for a registered face to appear after "follow me"

# ---------------------------------------------------------------- Logging
LOG_LEVEL = "INFO"
LOG_FILE = os.path.join(BASE_DIR, "logs", "wall_e.log")

# ======================= devices added in the first extension =======================
FACE_ENABLED = True
FACE_PORT = "/dev/wall-e-face"
FACE_BAUD = 115200
MEGA_PORT = "/dev/wall-e-mega"
DHT_PIN_NAME = "D6"                # BCM GPIO 6 (physical pin 31)

# ---------------------------------------------------------------- Servos (PCA9685): 4 x MG996R = two arms of 2 servos each (no neck servos)
# right arm CH2 base (S1), CH3 shoulder (S2) | left arm CH4 base (S3), CH5 shoulder (S4)   (CH0/CH1 neck: removed)
# (6 channels used; the end effectors are N20 gear motors on the L298N, not servos)
PCA9685_ADDR = 0x40
SERVO_MIN_US, SERVO_MAX_US = 600, 2400
SERVO_CH = {"neck_pan": 0, "neck_tilt": 1, "right_arm": (2, 3), "left_arm": (4, 5)}   # (base, shoulder)
NECK_ENABLED = False               # neck servos were removed: no neck commands are sent
NECK_HOME = {"pan": 90, "tilt": 150}
# Start-up / rest pose of each arm = your initial position  (S1 180, S2 180 | S3 0, S4 180)
ARM_HOME = {"right": {"base": 180, "shoulder": 180}, "left": {"base": 0, "shoulder": 180}}
# Left arm (carries the USB hand camera) poses while picking. ONE joint tilts the camera/hand: the SHOULDER (S4).
# ASSUMPTION: a LOWER shoulder angle lowers the hand toward the floor. If yours goes the other way, swap the
# numbers (READY < REACH). Calibrate with  python3 test_arm.py left
ARM_READY = {"base": 90, "shoulder": 140}                    # hand camera looking forward/down at the object
ARM_REACH = {"shoulder": 90}                                 # fully reached down (end of the reach sweep)
ARM_CARRY = {"shoulder": 150}                                # pose while carrying an object
ARM_BASE_MIN, ARM_BASE_MAX = 20, 160                         # base-servo range used while centring on an object
PLACE_POINTS = {"box": 150, "table": 30}                     # base-servo angle for each named place
PLACE_SHOULDER = 110                                         # shoulder angle while releasing at a place

# ---------------------------------------------------------------- N20 gripper motors on the L298N (NEW)
# L298N channel A -> right gripper, channel B -> left gripper. BCM numbers.
# Mechanics: the N20 shaft turns a screw drive. CLOCKWISE = grip, ANTICLOCKWISE = release.
# "Clockwise" is decided by how you wired the motor leads, so run test_arms_usb.py and, if the gripper
# does the opposite, set GRIPPER_INVERT[side] = True (no rewiring needed).
GRIPPER_PINS = {
    "right": {"en": 12, "in1": 16, "in2": 20},   # ENA, IN1, IN2   (physical pins 32, 36, 38)
    "left":  {"en": 13, "in1": 19, "in2": 26},   # ENB, IN3, IN4   (physical pins 33, 35, 37)
}
GRIPPER_INVERT = {"right": False, "left": False}  # True if "close" opens the gripper
GRIP_PWM_FREQ = 1000
GRIP_DUTY = 100                    # % duty while opening / closing (lower = gentler)
GRIP_CLOSE_SEC = 1.2               # N20 has no feedback: closing time (tune with test_gripper.py)
GRIP_OPEN_SEC = 1.2
GRIP_HOLD_DUTY = 30                # % duty kept on the motor after closing so the object does not slip
                                   # (0 = switch the motor off after closing)

# ---------------------------------------------------------------- Automatic pick-up (NEW)
PICK_ARM = "left"                  # the arm that carries the USB camera
PICK_CENTER_DEADZONE = 0.10        # object within +-10% of the frame centre counts as centred
PICK_APPROACH_TIMEOUT = 45         # seconds to find and drive up to the object
PICK_SEARCH_TIMEOUT = 25           # seconds of searching (turning) before giving up
PICK_TURN_SPEED = 140              # body turn speed while searching / centring
PICK_DRIVE_SPEED = 120             # body drive speed while approaching
PICK_STANDOFF_CM = 28              # stop approaching when the front sensor reads this (must be > 20)
PICK_NEAR_Y = 0.85                 # ...or when the object's bottom edge reaches this part of the V3 frame
PICK_ALIGN_TIMEOUT = 25            # seconds to centre the object under the hand camera
PICK_BASE_GAIN = 14                # degrees of base-servo movement per unit of horizontal error
PICK_BASE_DIR = 1                  # -1 if the base servo moves the WRONG way
PICK_REACH_RETRIES = 3             # times the robot nudges forward when the object is out of reach
PICK_NUDGE_SEC = 0.25              # length of each forward nudge
GRASP_BOX_RATIO = 0.55             # object height / hand-camera frame height when it is close enough


# ======================= v3 additions =======================
# ---- wheels: left/right were reversed (forward/back were right). True swaps the two sides in software.
WHEEL_SWAP_SIDES = True            # if left/right become correct but you edited FOLLOW_INVERT_TURN, set that to False
# ---- only the 4 obstacle sensors (front/right/left/rear on the Pi) are used. The 4 floor-facing cliff sensors
# ---- were removed (flash firmware/wheels_esp32.ino). The Pi therefore ignores any HAZARD messages.
CLIFF_SENSORS_ENABLED = False

# ---- external arm / neck motion unit: ESP32 #3 + PCA9685 (4 servos) + L298N (2 N20 grippers), USB cable to the Pi
MOTION_UNIT = "esp32"              # "esp32" = external unit (default).  "local" = old direct PCA9685 + GPIO wiring
MOTION_PORT = "/dev/wall-e-arm"    # udev name (see scripts/99-wall-e.rules)
MOTION_BAUD = 115200
MOTION_FIND_SEC = 10.0            # how long to keep asking the arm ESP32 "are you there?" on the configured port

# ---- gestures. S1..S4 -> (arm, joint):  S1/S2 = right arm base/shoulder (CH2/CH3),  S3/S4 = left arm base/shoulder (CH4/CH5)
GESTURE_ARM = "right"
GESTURE_SERVOS = {"s1": ("right", "base"), "s2": ("right", "shoulder"), "s3": ("left", "base"), "s4": ("left", "shoulder")}
GESTURE_INIT = {"s1": 180, "s2": 180, "s3": 0, "s4": 180}
GESTURE_STEP = 2                   # degrees per update (smaller = slower, smoother)
GESTURE_DELAY = 0.02               # seconds per update
HELLO_WAVES = 3                    # steps 2 and 3 of the hello sequence repeat this many times
HELLO_POSES = [                    # run once, then the WAVE poses repeat, then HELLO_END_POSE, then back to GESTURE_INIT
    {"s2": 90, "s1": 0},
]
HELLO_WAVE = [{"s2": 135, "s1": 0}, {"s2": 135, "s1": 30}]
HELLO_END_POSE = {"s2": 90}        # after the 3 waves S2 returns to 90 (S1 stays at 30), then the initial position
HANDSHAKE_POSE = {"s2": 90, "s1": 0}
HANDSHAKE_HOLD_SEC = 5

# ---- precise, camera-guided picking (no random arm movement)
PICK_SERVO_STEP = 1                # degrees per update while the hand camera guides the arm
PICK_SERVO_DELAY = 0.03            # seconds per update (1 deg / 0.03 s = about 33 deg/s)
PICK_MAX_CORRECTION = 4            # largest base-servo correction per camera frame (degrees)
PICK_CONFIRM_FRAMES = 3            # object must stay centred this many frames before the arm goes down
PICK_REACH_STEP = 0.04             # reach progress (0..1) per camera check: smaller = slower, more precise
PICK_LOST_FRAMES = 6               # frames without the object before the arm stops and backs off
PICK_BODY_ALIGN_SEC = 0.10         # length of each small body-turn pulse used to centre the object
USB_CAM_FPS = 15


# ======================= v3.9 additions: activation, Telegram, DHT22 + MQ-2, alerts =======================
# ---- activation: WALL-E powers on DORMANT (no listening, no moving) and waits for "activate" (terminal or Telegram)
START_ACTIVATED = False            # True = old behaviour (active immediately after start-up)

# ---- Telegram.  Create the bot with @BotFather (gives the TOKEN). Run  python3 test_telegram.py  to find your CHAT ID.
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = os.environ.get("WALLE_TELEGRAM_TOKEN", "PASTE_BOT_TOKEN_HERE")
TELEGRAM_CHAT_ID = os.environ.get("WALLE_TELEGRAM_CHAT_ID", "PASTE_CHAT_ID_HERE")   # only THIS chat can command the robot
TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_POLL_TIMEOUT = 25
TELEGRAM_MAX_AGE_SEC = 120         # commands older than this are ignored (never act on a stale "follow me")
TELEGRAM_DROP_BACKLOG = True       # commands sent while WALL-E was off are discarded at start-up
TELEGRAM_NOTIFY_FAILURES = True    # tell me on Telegram when WALL-E could not do something
SEND_WIFI_PASSWORD = False          # include the WiFi password in the "online" message (False = name + IP only)
WIFI_SSID = ""                     # optional manual override if auto-detection fails
WIFI_PASSWORD = ""                 # optional manual override if the password cannot be read automatically
CAPTURE_DIR = os.path.join(BASE_DIR, "captures")
CAPTURE_KEEP = 100                 # newest pictures kept in captures/

# ---- DHT22 (temperature + humidity): data pin DHT_PIN_NAME above (D6 = GPIO6, physical pin 31), 3.3 V, GND, 10k pull-up to 3.3 V
ENV_ENABLED = True                 # False = use the old sensors/environment.py monitor instead
DHT_ENABLED = True
DHT_TYPE = "DHT22"
DHT_READ_SEC = 3.0
ENV_LOG_SEC = 60                   # print the readings in the terminal/log every N seconds (0 = only when asked)

# ---- MQ-2 (smoke / LPG / CO) via ADS1115 on the Pi's I2C bus (SDA GPIO2, SCL GPIO3, address 0x48, MQ-2 AO -> A0)
MQ2_ENABLED = True
MQ2_ADS_ENABLED = True
I2C_BUS = 1
MQ2_ADS_ADDR = 0x48
MQ2_ADS_CHANNEL = 0
MQ2_VCC = 5.0                      # the MQ-2 module is powered with 5 V
MQ2_RL_KOHM = 5.0                  # load resistor on the module (usually 5k; some boards 1k or 10k - read the SMD code)
MQ2_DIVIDER_R1_K = 100.0           # AO -> R1 -> ADS1115 input ;  input -> R2 -> GND.  Keeps 5 V down to 3.3 V (ADS1115 on 3.3 V!)
MQ2_DIVIDER_R2_K = 200.0
MQ2_CLEAN_AIR_RATIO = 9.83         # datasheet: Rs/R0 in clean air
MQ2_R0_KOHM = 0                    # 0 = use the saved calibration (data/mq2_r0.json), made automatically the first time
MQ2_WARMUP_SEC = 120               # no gas alarms while the sensor heats up (a new MQ-2 needs 24 h of power once for best accuracy)
MQ2_DO_PIN = None                  # optional: MQ-2 DO pin -> GPIO (BCM number, through a divider to 3.3 V). None = not used
MQ2_DO_ACTIVE_LOW = True           # most modules pull DO LOW when gas is present
GAS_ALERT_RATIO = 2.0              # alarm when Rs/R0 falls to this (clean air = 9.8; about 130 ppm LPG-equivalent). Raise = more sensitive
GAS_CLEAR_RATIO = 3.0              # "all clear" when it is back above this
GAS_ALERT_CONFIRM = 3              # consecutive readings needed
GAS_ALERT_REPEAT_SEC = 60          # repeat the alarm this often while the gas stays
AIR_BANDS = [(7.5, "Good"), (4.5, "Moderate"), (2.0, "Poor")]   # ratio >= value -> label; below the last = Hazardous

# ---- alarms
ALERTS_WHILE_DORMANT = True        # unknown-face and gas alerts also work before /activate
UNKNOWN_ALERT_ENABLED = True
UNKNOWN_CONFIRM_PASSES = 3         # face passes in a row (1 per second normally)
UNKNOWN_MAX_SIM = 0.30             # best similarity to any registered person must be <= this (match threshold is 0.363)
UNKNOWN_MIN_FACE = 0.07            # face width / frame width (ignores tiny far-away faces)
UNKNOWN_ALERT_COOLDOWN = 60        # seconds between two unknown-face alerts
ALERT_BUZZER_PIN = None            # optional active buzzer on a GPIO (BCM number); None = no buzzer
