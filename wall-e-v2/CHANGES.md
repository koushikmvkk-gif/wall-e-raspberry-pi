# WALL-E v3.9 — what changed and how to connect it

**v3.9 (Telegram, activation, DHT22 + MQ-2, alarms):** WALL-E powers on DORMANT and messages you "ONLINE" with network name and IP by default. It is woken with `activate` in the terminal or `/activate` in Telegram, and then every feature can be controlled from Telegram. Temperature / humidity / air quality in the terminal and Telegram; alarm with a picture for an unknown face; alarm for harmful gas. **Section L at the end.**

**v3.8 (neck removed, new Hi):** the arm unit has 4 servos (S1-S4, PCA9685 channels 2-5); no neck servos. All pins and wiring are unchanged. Hi = initial -> (S2 90, S1 0) -> [(S2 135, S1 0) -> (S2 135, S1 30)] x3 -> S2 90 -> initial, in the firmware (web button) and on the Pi (voice).

**v3.7 (both ESP32 boards at once, microphone):** each USB board is now identified by what it answers, not by plug order; microphone can be chosen by name; `scripts/usb_health.sh` and `test_mic.py`. Section K.

**v3.6 (arm unit <-> Pi link, OLED):** the Pi now keeps asking for the arm ESP32 for 10 s and says clearly if it cannot find it; new `test_arm_link.py`; firmware answers faster, finds the OLED on several wirings and has a Diagnostics button on its web page. Section J.

**v3.5 (follow me wobble + camera view):** turning is now done in short self-calibrating pulses (no more left-right wobble) and the camera view always works (browser) plus a window on the Pi screen when possible. Section I.

**v3.4 (follow me):** search mode removed; the locked person is tracked even when face recognition flickers, and is always steered to the centre of the frame. Section H at the end.

**v3.3 (arm unit, two modes):** `firmware/arm_esp32.ino` now runs AUTO (Pi over USB) or STANDALONE (WiFi hotspot + OLED + web page with 6 sliders and Hi / Shake hand / Pick object buttons). Section G at the end.

**v3.2 (faces):** train several people with `train_faces.py capture <name>`; "follow me" now locks onto the FIRST REGISTERED face that appears and ignores everyone else (strangers are ignored). Details in section F at the end.

**v3.1 fix:** the arm/neck unit is now **6 x MG996R (180°)** = 2 neck + 2 per arm (was 8 with 3 per arm), plus the L298N N20 end effectors. The robot now starts in your **initial position** and all gesture/pick code uses only base + shoulder per arm.

## 1. Summary of changes
| # | Change | Where |
|---|---|---|
| 1 | **Left/right fixed.** The two wheel sides were reversed (forward/back were right). `WHEEL_SWAP_SIDES = True` swaps them in software. If you had set `FOLLOW_INVERT_TURN = True` to compensate, set it back to `False`. | `config.py`, `hardware/motor_bts7960.py` |
| 2 | **Only 4 ultrasonic sensors** (front, right, left, rear on the Pi). The 4 floor/cliff sensors are removed from the wheel ESP32 firmware and ignored by the Pi (`CLIFF_SENSORS_ENABLED = False`). | `firmware/wheels_esp32.ino` |
| 3 | **Follow me:** keeps your face centred by moving the robot, shows the camera window (or a web page over SSH), keeps listening until you say "stop", never gives up searching. (Unchanged from the previous drop.) | `wall_e_main.py`, `vision/viewer.py` |
| 4 | **Arms + neck (6 servos) + N20 grippers run on an external ESP32 (#3)** with the PCA9685 and the L298N, connected to the Pi by a USB cable. | `firmware/arm_esp32.ino`, `hardware/motion_unit.py` |
| 5 | **USB webcam stays on**: auto-reconnect, MJPG 15 fps, and a script that disables USB power-saving. | `vision/perception.py`, `scripts/fix_usb_power.sh` |
| 6 | **Hello** (says hello + waves) and **handshake** gestures. | `hardware/gestures.py` |
| 7 | **Precise pick-up**: the hand camera guides every arm movement slowly (1 degree per update, no random sweeping). | `hardware/pick_place.py` |

## 2. Voice commands
| Say | Result |
|---|---|
| "hello" / "hi" / "hello wall-e" / "say hi" | Says Hello (or Hi), adds your name if it knows you, and waves (hello sequence) |
| "shake hands" / "handshake" | Handshake pose, holds 5 s, returns to the initial pose |
| "follow me" / "follow Priya" | Follow with the camera window; "stop" ends it |
| "pick up the cup" / "pick up the pencil and put it in the box" | Slow camera-guided pick (left arm + hand camera) |
| "can you see a pencil" / "who am I" | Answers by voice (only when asked) |
| "go left" / "go right" | Now turns the correct way |

## 3. Gesture sequences (as you specified)
* **Initial position:** S1 = 180, S2 = 180, S3 = 0, S4 = 180
* **Hello:** initial → S2 90, S1 0 → **[S2 135, S1 0 → S2 135, S1 30] × 3** → initial
* **Handshake:** initial → S2 90, S1 0 (hold 5 s) → initial

ASSUMPTIONS to confirm (all in `config.py`, one line each):
* **S1..S4 mapping:** `GESTURE_SERVOS`: S1 = right arm base (CH2), S2 = right arm shoulder (CH3), S3 = left arm base (CH4), S4 = left arm shoulder (CH5). Hello/handshake only move S1 and S2 (right arm); S3/S4 just sit at 0/180.
* **Pick-up uses the left arm (S3 pans, S4 lowers).** Poses are starting guesses that assume a LOWER S4 angle lowers the hand; if yours goes up, swap `ARM_READY` / `ARM_REACH` shoulder numbers.
* In the handshake you wrote "s-0 degree": it is taken as **S1 = 0**.
* Run `python3 test_gesture.py hello --dry` first (prints angles, moves nothing).

## 4. ESP32 #3 (arm unit) connections
### 4.1 ESP32 → PCA9685 (servo driver)
| ESP32 #3 | PCA9685 |
|---|---|
| GPIO 21 (SDA) | SDA |
| GPIO 22 (SCL) | SCL |
| 3V3 | VCC |
| GND | GND |
| — | V+ : separate 6 V, 10 A servo supply (+) |
| — | servo-supply GND tied to ESP32 GND |

### 4.2 PCA9685 channels → servos (6 x MG996R, 180°)
| Channel | Servo |
|---|---|
| CH0 | Neck pan |
| CH1 | Neck tilt |
| CH2 / CH3 | Right arm base / shoulder (= S1 / S2) |
| CH4 / CH5 | Left arm base / shoulder (= S3 / S4, hand camera arm) |
| CH6 – CH15 | Not used |

### 4.3 ESP32 → L298N → N20 motors
| ESP32 #3 | L298N | Goes to |
|---|---|---|
| GPIO 25 | ENA | Right gripper speed (PWM) |
| GPIO 26 | IN1 | Right gripper direction |
| GPIO 27 | IN2 | Right gripper direction |
| GPIO 32 | ENB | Left gripper speed (PWM) |
| GPIO 33 | IN3 | Left gripper direction |
| GPIO 18 | IN4 | Left gripper direction |
| GND | GND | common ground |
| — | OUT1, OUT2 | Right N20 motor |
| — | OUT3, OUT4 | Left N20 motor |
| — | +12V terminal | Motor battery + (6–9 V). L298N drops ~2 V. Remove the ENA / ENB jumpers. |

Clockwise = close (grip), anticlockwise = release. If it is the other way round, swap the two motor wires or set `GRIPPER_INVERT[side] = True`.

### 4.4 ESP32 #3 → Raspberry Pi 5
USB cable from the ESP32 to a Pi USB port (use the powered hub if you have one). It shows up as `/dev/wall-e-arm` once the udev rule is installed (`scripts/99-wall-e.rules`).
**No servo or gripper wires go to the Pi any more** — the old Pi I2C (GPIO 2/3) and GPIO 12/13/16/19/20/26 connections are removed.

## 5. Install steps
1. **Flash the arm ESP32:** Arduino IDE → install "Adafruit PWM Servo Driver Library" → open `firmware/arm_esp32.ino` → board "ESP32 Dev Module" → Upload.
2. **Re-flash the wheel ESP32** with `firmware/wheels_esp32.ino` (cliff sensors removed). Unplug the 4 floor sensors.
3. **Name the USB devices:** edit `scripts/99-wall-e.rules` (serial numbers), copy to `/etc/udev/rules.d/`, run `sudo udevadm control --reload-rules && sudo udevadm trigger`. Check with `ls -l /dev/wall-e-*`.
4. **USB camera power fix:** `sudo bash scripts/fix_usb_power.sh` then reboot.
5. Tests, in this order: `test_usbcam.py` → `test_arm.py left` → `test_gripper.py` → `test_gesture.py hello --dry` → `test_gesture.py hello` → `test_pick.py look cup` → `test_pick.py pick cup` → `wall_e_main.py`.

## 6. Settings you may need to tune (`config.py`)
| Setting | Meaning |
|---|---|
| `WHEEL_SWAP_SIDES` | `True` fixes left/right. Set `False` if you rewire the motors instead. |
| `PICK_SERVO_STEP`, `PICK_SERVO_DELAY` | Arm speed while picking (1 deg / 0.03 s). Larger = faster. |
| `PICK_MAX_CORRECTION`, `PICK_CONFIRM_FRAMES` | Largest base correction per frame; frames the object must stay centred. |
| `PICK_REACH_STEP` | How far the arm lowers per step (0.04 = 25 steps). |
| `PICK_BASE_DIR` | `-1` if the base servo moves the wrong way when centring. |
| `GESTURE_STEP`, `GESTURE_DELAY` | Wave speed. |
| `ARM_HOME / ARM_READY / ARM_REACH / ARM_CARRY / PLACE_SHOULDER` | Arm poses. HOME = your initial position. Others are starting guesses — calibrate with `test_arm.py left`. |

## 7. If the USB webcam still switches off
1. Run `dmesg -w` and look for `USB disconnect` / `under-voltage` when it happens. Under-voltage → better 5 V 5 A supply.
2. Run `sudo bash scripts/fix_usb_power.sh` and reboot.
3. Use a short, good-quality cable; the cable that follows the moving arm can break internally — strain-relief it, or use a powered USB hub for the webcam.
4. Watch `python3 test_usbcam.py`: the line `[camera OK] .. reconnects=N` shows each drop and automatic recovery.


---
## F. Face training and "follow me" (v3.2)

Face data lives in `faces/<name>/*.jpg` (photos) and `faces/face_db.npz` (what WALL-E compares against).
Stop `wall_e_main.py` before training: the camera can only be used by one program.

```bash
cd ~/wall-e && source venv/bin/activate
python3 train_faces.py capture koushik     # live window: SPACE = photo, A = auto-take 12, Q = finish (trains automatically)
python3 train_faces.py capture chandana    # repeat for every person
python3 train_faces.py import dataset      # optional: import old dataset/<name>/*.jpg photos
python3 train_faces.py list                # who is trained, how many samples
python3 train_faces.py test                # live names on screen (q to quit)
python3 train_faces.py remove chandana     # forget a person (photos deleted too)
```
Take 15+ photos per person: straight, left, right, up, down, smiling, with and without glasses, bright and dim light.
The window only saves a photo when exactly one clear face is in view (green box).

**Follow me:** say "follow me" -> WALL-E waits up to `FOLLOW_BIND_TIMEOUT` (15 s) for a registered face; the first one that
appears is locked (two faces in the same picture: the closer one). It then follows only that person (green box in the
camera window) and ignores the others. "Follow Chandana" follows that specific person. Say "stop" to end.
`FOLLOW_REGISTERED_ONLY = False` in `config.py` lets it follow an unregistered stranger when nobody trained is in view.


---
## G. Arm ESP32: AUTO mode (Pi) and STANDALONE mode (WiFi page + OLED)  (v3.3)

**How it chooses.** The Pi sends a heartbeat every second. Heard in the last 3 s = **AUTO** (the Pi runs everything, the web page is locked).
Not heard (USB unplugged, Pi off or not running WALL-E) = **STANDALONE**. It switches back and forth by itself.
After power-up it waits 4 s ("Looking for the Pi...") before deciding.

**Before uploading:** copy `firmware/secrets.example.h` to `firmware/secrets.h` and set your own 2.4 GHz hotspot and fallback access point credentials. `secrets.h` is ignored by Git.
If the hotspot is not found within 20 s, the ESP32 creates its own WiFi `WALLE-ARM` (a locally configured password) and the OLED shows `http://192.168.4.1`.

**OLED (0.96" SSD1306, I2C 0x3C/0x3D)** now has its OWN I2C bus on separate pins (nothing shared with the PCA9685):

| OLED pin | ESP32 |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SDA | **GPIO19** |
| SCL | **GPIO23** |

PCA9685 stays on SDA = GPIO21, SCL = GPIO22 only.

Libraries to install: Adafruit PWM Servo Driver, **Adafruit SSD1306**, **Adafruit GFX**.

**Using it:** power the ESP32 without the Pi -> the OLED shows `Joining hotspot...` then `http://<ip>`. Put your phone/laptop on the same hotspot and open that address.
The page has: **Hi**, **Shake hand**, **Pick object**, Home, Stop, six sliders (neck pan, neck nod, S1-S4) and Open/Close for both grippers.
Neck sliders are limited to the same ranges as on the Pi (pan 30-150, nod 100-170). Sequences use your exact poses
(initial S1 180, S2 180, S3 0, S4 180; Hi = S2 90/S1 0 then 135/0 <-> 135/30 three times; Shake hand = S2 90/S1 0 held 5 s).

**Pick object in standalone is a fixed blind routine** (no camera on the ESP32): open the left gripper, swing S3 to 90, S4 140 -> 90 slowly,
close, lift S4 to 150. Place the object in front of the open gripper first. It assumes a lower S4 angle lowers the hand (swap 140/90 in `SEQ_PICK` if not).
The camera-guided pick-up still needs the Pi (AUTO mode). Press Home to return, "Open L" to release.

**First power-up in standalone:** servos that have never been commanded jump once to the initial position (like the Pi does at start-up).
Keep the arms clear of obstacles the first time.

**OLED not lighting up?** Open the Serial Monitor (115200) and reset the ESP32. It prints `I2C devices: 0x.. 0x..` and `OLED found` / `OLED NOT FOUND`.
* List shows `0x3C` (or `0x3D`) but no picture -> wrong display chip, see the 1.3" / SH1106 note below.
* The monitor prints two lists: `Servo bus` (expect 0x40) and `OLED bus` (expect 0x3c or 0x3d). Empty OLED list -> check VCC = 3V3, GND, SDA = GPIO19, SCL = GPIO23.
* `PCA9685 NOT FOUND` -> the servos cannot move: check PCA9685 VCC (3V3), GND, SDA = GPIO21, SCL = GPIO22 (the OLED also shows SERVO BOARD MISSING). Many modules have a different pin ORDER (VCC/GND swapped), read the labels printed on yours.
* A 7-pin module (CS, DC, RES) is SPI, not I2C: it will not work with this wiring.


---
## H. Follow me: always centred, no search mode (v3.4)

**Why it kept "searching" before:** after locking on you, WALL-E only accepted a face the recogniser *named* as you. Recognition flickers
(head turn, light, motion), one "unknown" picture counted as "lost" and it started spinning to search.

**Now:**
* After the lock, your face is tracked by **position** too: a face the recogniser calls "unknown" right where you just were is still you
  (`FOLLOW_IDENTITY_GRACE` = 10 s without a named picture; a face named as another registered person is never followed).
* It steers every picture to keep you in the centre (dead-zone +-10%, `FOLLOW_CENTER_DEADZONE`), turning on the spot first when you are far off to the side,
  and drives forward/back to keep a safe distance.
* **No search mode** (`FOLLOW_SEARCH_ENABLED = False`): if you leave the view it stops and waits (screen shows WAITING FOR YOU) and follows again the moment you are seen. It never spins around. Body tracking (face turned away) still works for 12 s.
* Say "stop" to end follow mode.

**If it never locks on after "follow me"** (the screen stays on LOOKING FOR YOU, then "no one to follow"): the recogniser does not recognise you.
Run `python3 train_faces.py test` (stop wall_e_main first). Retrain with more photos (`capture`), or make matching more tolerant by lowering
`FACE_MATCH_THRESHOLD` in `config.py` (0.363 -> 0.30). If the turn direction is wrong, flip `FOLLOW_INVERT_TURN`.


---
## I. Left-right wobble and the camera view (v3.5)

**Wobble.** The camera picture is always a little old (about 0.2-0.4 s). A continuous turn keeps turning until the *next* picture arrives, so it overshoots,
then turns back, and so on. Now WALL-E turns in a short pulse, stops, waits `FOLLOW_SETTLE_SEC` (0.35 s) for a clean picture and only then looks again.
Each pulse removes only 70% of the error (`FOLLOW_PULSE_FRACTION`) and WALL-E measures how far the picture really moved and learns your robot's turn speed by itself
(first pulses are short). While driving forward it steers more gently (`FOLLOW_ARC_GAIN`, `FOLLOW_ARC_MAX`).
In a simulation with picture delay it crossed the centre line 0-1 times instead of 14-18 times, for slow and fast turning robots.

Tuning (config.py):
* still wobbles -> raise `FOLLOW_SETTLE_SEC` to 0.5, lower `FOLLOW_TURN_MIN` (e.g. 90) and `FOLLOW_PULSE_FRACTION` to 0.6
* reacts too slowly -> `FOLLOW_SETTLE_SEC` 0.25, `FOLLOW_PULSE_FRACTION` 0.8
* keeps turning one way and never centres -> flip `FOLLOW_INVERT_TURN`
* `FOLLOW_PULSE_TURN = False` brings back the old continuous turning

**Camera view.**
* The browser view is now ALWAYS on: open `http://<pi-ip>:8080` (`hostname -I` shows the IP) from any phone/laptop on the same network. The address is printed when follow starts.
* A window on the Pi's own screen opens too, but only if the program has a `DISPLAY` (monitor or VNC desktop terminal). Over SSH, or on a Wayland-only
  session, there is no DISPLAY: run `export DISPLAY=:0` first (desktop logged in on the Pi), or just use the browser.
* The window is now drawn by the main loop. Before it was drawn by a background thread, which OpenCV windows do not handle reliably on the Pi.
* It shows the centre line and band, the green box on the person being followed, and the mode (FOLLOWING / WAITING FOR YOU) and wheel command.


---
## J. Arm unit does nothing when the Pi is connected / OLED dark (v3.6)

**What was wrong (found by reading the code):**
* The Pi searched for the ESP32 for only about 3 s. If the ESP32 was still busy starting (it resets when the USB port opens) the Pi gave up,
  and because the failure was only a log line the arm, neck and gestures were silently switched off. Now it asks every 0.7 s for 10 s,
  tries not to reset the board when opening, and prints `*** ARM UNIT NOT CONNECTED ***` plus what each port answered.
* The firmware printed "READY" only at the end of a slower start-up (I2C scans). It now says READY first, never scans the whole bus at start, and a missing I2C device cannot block it for more than 20 ms.
* The OLED library restarted the I2C bus on default pins (breaking custom pins). It is now told not to. The OLED is looked for on GPIO19/23, then with SDA/SCL swapped, then on the servo wires GPIO21/22.

**Do these in order:**
1. Upload the new `arm_esp32.ino`. Serial Monitor (115200) must show `READY WALLE-ARM`, then `PCA9685 found`, then `OLED: GPIO19/23` (or `NOT FOUND`).
2. USB cable out of the Pi, power the ESP32 some other way, open its web page, press **Diagnostics**: it lists every I2C device on both buses, whether the PCA9685 (0x40) and OLED answer, and the Pi-link counters.
3. Plug the ESP32 into the Pi, stop `wall_e_main.py`, run `python3 test_arm_link.py`. It prints, step by step: ports, which port answers, what the ESP32 says (`STATUS ... pca=OK oled=...`), AUTO mode, and (if you say y) wiggles the neck pan.
4. Start WALL-E. The log must contain `Arm motion unit found on /dev/ttyUSB?` and `Arm unit: STATUS mode=AUTO pca=OK ...`.
   If it does not, the message lists what every port said. If `/dev/wall-e-arm` does not exist (udev rule not installed) set `MOTION_PORT = "/dev/ttyUSB1"` (the port the test found) in `config.py`.

**Reading the results**
* `pca=MISSING` -> servo board wiring (3V3, GND, SDA GPIO21, SCL GPIO22). Nothing can move.
* Link OK, `pca=OK`, but no movement -> servo power: separate 6 V into the PCA9685 `V+` terminal, its ground joined to the ESP32 ground, servo plugged on channels 0-5 with the signal wire on the right side.
* `oled=none` and Diagnostics shows no 0x3c/0x3d on either bus -> the OLED is not electrically connected (VCC to 3V3, GND, SDA, SCL; check the pin order printed on the module) or it is not an I2C module.
* `Permission denied` on the port -> `sudo usermod -aG dialout $USER`, then log out and in.


---
## K. Wheel ESP32 + arm ESP32 connected together, and the USB microphone (v3.7)

**Cause of "nothing works with both connected, wheels work alone".** Both ESP32 boards look identical to Linux (`/dev/ttyUSB0`, `/dev/ttyUSB1`).
The wheel controller used the first port that merely *opened*. With both boards connected, whichever board enumerated first as `ttyUSB0`
was taken by the wheels, so wheel commands went to the arm board (or the arm code probed the wheel port at the same time). I reproduced this:
with the arm board on `ttyUSB0` the old code left the arm unit "not found" and the wheels talking to the wrong board.

**Now:**
* `hardware/usb_ports.py` asks every USB serial port who it is (`PING` / `?`): arm board = `PONG WALLE-ARM`, wheel board = `STATUS L=..`.
  Plug order no longer matters. The face ESP32 and Mega are left alone if `/dev/wall-e-face` / `/dev/wall-e-mega` exist.
* The wheel controller only accepts a port that answers as the wheel board; the arm unit only one that answers as the arm board.
* Ports are opened with an exclusive lock, so two parts of the program can never use the same port.
* The udev names (`/dev/wall-e-motor`, `/dev/wall-e-arm`) are still used when they exist and are correct; if not, the search above runs once at start-up (1-4 s).
* `python3 test_arm_link.py` now shows which board it found on which port.

**Microphone.** `AUDIO_DEVICE = 1` is only a position in the list of audio devices; it shifts when other USB devices are connected, so with everything plugged in
the program can listen to the wrong device. Run `python3 test_mic.py` (add `record` to test), then set in `config.py` a word from the microphone's name:
`AUDIO_DEVICE_NAME = "USB PnP"`. The number is then looked up at every start. (I could not see `ai/speech.py` in the zip, so this works only if it reads `config.AUDIO_DEVICE` -
it does so when the setting is read at start-up; tell me if the mic still misbehaves.)

**If a USB device still drops out when everything is connected** it is usually power: run `bash scripts/usb_health.sh` right after it happens.
`Under-voltage detected` / `vcgencmd get_throttled` not `0x0` / `USB disconnect` lines mean: use the Pi 5 official 5 V 5 A supply, run `sudo bash scripts/fix_usb_power.sh`
once, and put the two ESP32 boards on a **powered USB hub**. Also spread the devices: webcam on a blue USB 3 port, microphone on a black port.


---
## L. Telegram, activation, DHT22 + MQ-2, alarms (v3.9)

### L1. Set up Telegram (5 minutes)
1. In Telegram talk to **@BotFather** -> `/newbot` -> copy the **token**.
2. Open your new bot, press **START**.
3. `cd ~/wall-e && source venv/bin/activate && pip install -r requirements-v3_9.txt`
4. Put the token in `config.py` (`TELEGRAM_BOT_TOKEN`), run `python3 test_telegram.py` -> it prints **your chat id** -> put it in `TELEGRAM_CHAT_ID`.
5. Run `python3 test_telegram.py` again: you get the "ONLINE" message (WiFi name, password, IP).
Only YOUR chat id can command the robot; messages from anybody else are ignored. Keep the bot token private (anyone with it can read/send as the bot).

### L2. Activation
* On power-up WALL-E is **dormant**: it sends the ONLINE message, but does not listen, move, wave or speak.
* **Wake it:** type `activate` in the terminal running `wall_e_main.py`, or send `/activate` (button "Activate") in Telegram. `/deactivate` puts it back to sleep.
* Dormant still works: sensors, alarms (unknown face, gas), `/photo`, `/temp`, `/status`, `/look`, `/stop`, `/ip`. (`ALERTS_WHILE_DORMANT = False` turns the alarms off until activated; `START_ACTIVATED = True` brings back the old "active at start" behaviour.)
* **Message on every power-on:** `sudo bash scripts/install_service.sh` makes WALL-E start by itself at boot. Under the service there is no terminal, so use `/activate` in Telegram. Log: `journalctl -u wall-e -f`.

### L3. Commands (Telegram buttons / slash commands, and the same words typed in the terminal)
| Command | Needs `/activate`? | What it does |
|---|---|---|
| `/activate` `/deactivate` `/status` `/help` | no | wake / sleep / state / list |
| `/stop` | no | stops motors, follow, explore, gestures **immediately** (0.1 s) |
| `/hi` | yes | says Hi (+ name if known) and waves |
| `/handshake` | yes | handshake pose |
| `/follow` `/follow priya` | yes | follow me / that person |
| `/explore`, `/forward 2`, `/back 2`, `/left 1`, `/right 1` | yes | wander / move (seconds) |
| `/pick cup`, `/pick pencil to box` | yes | camera-guided pick-up |
| `/speak hello` , `/learn priya` | yes | say aloud / learn the face in front of it |
| `/photo`, `/photo hand`, `/photo both` | no | picture from front / hand / both cameras (also saved in `captures/`) |
| `/temp` (or `/air`, `/gas`) | no | temperature, humidity, air quality |
| `/look` | no | "what do you see" |
| `/alerts on|off` | no | switch the alarms |
| `/calibrate` | no | MQ-2 clean-air reference |
| `/ip` | no | WiFi name, password, IP |
Any normal sentence ("go left for 2 seconds", "follow me") is handled like a voice command once activated.
**/stop is never queued**: actions run in worker threads, so it is heard even in the middle of a movement. `/follow` and `/explore` are started by the main loop, which can take up to `AUDIO_TIMEOUT` (5 s) to notice.
Commands older than 2 minutes, and anything sent while WALL-E was off, are ignored (an old "follow me" can never start it by surprise).

### L4. Wiring
**DHT22** (pin was already `DHT_PIN_NAME = "D6"`)
| DHT22 | Pi 5 |
|---|---|
| VCC | 3V3 (pin 1) |
| DATA | GPIO6 (pin 31) + 10 k resistor from DATA to 3V3 (not needed on 3-pin modules that already have it) |
| GND | GND |

**MQ-2 through an ADS1115** (the Pi has no analog input). Enable I2C: `sudo raspi-config` -> Interface Options -> I2C. Check: `sudo i2cdetect -y 1` shows `48`.
| ADS1115 | Connects to |
|---|---|
| VDD | Pi **3V3** (NOT 5 V: the I2C lines would then be 5 V and can damage the Pi) |
| GND | GND |
| SDA / SCL | GPIO2 (pin 3) / GPIO3 (pin 5) |
| ADDR | GND (address 0x48) |
| A0 | **middle of a divider** from the MQ-2 AO pin: AO -> 100 k -> A0 -> 200 k -> GND (turns 5 V into 3.3 V) |

| MQ-2 module | Connects to |
|---|---|
| VCC | 5 V (pin 2 or 4; it draws ~150 mA for its heater) |
| GND | GND (common with everything) |
| AO | the 100 k / 200 k divider above |
| DO (optional) | GPIO through a divider to 3.3 V, then set `MQ2_DO_PIN` (e.g. 21) in config.py |
The GPIO6 / I2C pins were free after the arm unit moved to its own ESP32. If your MQ-2 board has a 1 k or 10 k load resistor (not 5 k), set `MQ2_RL_KOHM`.

### L5. MQ-2 honesty and calibration
* The MQ-2 is a hobby sensor: it detects smoke / LPG / CO / methane **together** and cannot tell them apart. The ppm numbers are rough; the alarm uses the Rs/R0 ratio (clean air = 9.8, alarm at 2.0 or lower).
* A new MQ-2 should be powered ~24 h once. After each power-up it needs ~2 min (`MQ2_WARMUP_SEC`) with no alarms.
* **Calibration:** the first time, WALL-E calibrates in the air around it and saves `data/mq2_r0.json` (and tells you on Telegram). Do it in CLEAN air: `/calibrate` or `python3 test_env_sensors.py calibrate`. It does NOT recalibrate at every start, so a gas leak present at power-on is still detected.
* Test the alarm safely with a lighter's unlit gas (a short puff, no flame) or a just-blown-out match near the sensor. Too sensitive / not sensitive enough -> `GAS_ALERT_RATIO` (higher = more sensitive).
* This is a convenience alarm, NOT a certified gas or fire detector. Do not rely on it for safety.

### L6. Unknown-face alarm
Uses the existing face recogniser on the front camera. It alerts only when the face is clearly not any registered person (similarity <= `UNKNOWN_MAX_SIM` 0.30, the match threshold is 0.363), is big enough, is seen 3 passes in a row, and not within 60 s of the last alert. You get the picture (red box, "UNKNOWN") on Telegram, it is saved in `captures/`, a line + bell appear in the terminal, and an optional buzzer (`ALERT_BUZZER_PIN`) beeps. **Nothing is sent if nobody is registered yet** (train with `train_faces.py capture <name>`), and nothing while it is learning a face (`/learn`). Too many false alarms for a registered person -> train more photos or lower `UNKNOWN_MAX_SIM` (0.25); missing strangers -> raise it (0.33).
`vision/perception.py` got one small change: every recognised face now also carries `sim` (its best similarity), which this uses.

### L7. WiFi password
The ONLINE message includes the WiFi name and IP by default. Password sharing is disabled in this repository configuration; do not enable it unless you have reviewed the Telegram privacy implications. Telegram chats are not end-to-end encrypted by default. The password is read with `nmcli`. If it says "could not be read": put it in `config.py` (`WIFI_PASSWORD = "..."`), or allow just that command (replace `pi` with your user):
`echo 'pi ALL=(root) NOPASSWD: /usr/bin/nmcli -s -g 802-11-wireless-security.psk connection show *' | sudo tee /etc/sudoers.d/wall-e-wifi && sudo chmod 440 /etc/sudoers.d/wall-e-wifi`

### L8. Files
New: `remote/` (telegram_bot.py, commands.py, console.py, netinfo.py), `monitoring/` (env_sensors.py, security.py, capture.py), `test_telegram.py`, `test_env_sensors.py`, `scripts/wall-e.service`, `scripts/install_service.sh`, `requirements-v3_9.txt`.
Changed: `wall_e_main.py` (dormant/activate, notify, emergency stop, start-up wiring), `config.py` (new block at the end), `vision/perception.py` (`sim`).
The new `EnvSensors` replaces the old `sensors/environment.py` monitor (both would fight for the DHT pin). Set `ENV_ENABLED = False` to go back to the old one; your `sensors/` folder is untouched.
Tested here with simulated hardware (fake ADS1115, DHT, camera, faces and a fake Telegram server): online message, dormant refusal, activate, hi, handshake, move, stop, follow, unknown-face alarm (incl. cooldown and flicker), gas alarm + all clear, deactivate. **Not tested on real hardware**: the DHT22 on the Pi 5, the ADS1115/MQ-2 readings and your WiFi password lookup.
