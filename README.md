# WALL-E

<p align="center">
  <img src="assets/wall-e-real.jpg" alt="WALL-E Raspberry Pi home companion robot with illuminated LED face" width="760">
</p>

<p align="center"><strong>Wireless Autonomous Life-Like Electronic</strong><br>
A modular Raspberry Pi home companion robot for mobile interaction, local vision, remote monitoring, and environmental sensing.</p>

<p align="center">
  <a href="#what-it-does">Capabilities</a> ·
  <a href="#system-at-a-glance">Architecture</a> ·
  <a href="#project-documents">Project documents</a> ·
  <a href="#validation-status">Validation</a>
</p>

## About the project

WALL-E brings together a four-wheel robot, expressive LED face, voice commands, face recognition, person following, remote Telegram controls, and indoor environment monitoring. A Raspberry Pi 5 coordinates the high-level features. Dedicated ESP32 boards handle time-sensitive display, motor, and arm tasks. A separate ESP32-S3 Xiaozhi AI chatbox runs independently of the robot controller.

The project is designed as a student-built, modular home automation platform. The supplied report records a build cost of **INR 39,600**. This is the project’s reported historical cost, not a current parts quotation.

## What it does

- **Recognizes and follows people:** YuNet face detection and SFace recognition run on the Raspberry Pi. The follow controller centers an enrolled person in the camera view and uses four ultrasonic sensors as an obstacle guard.
- **Responds to voice commands:** the Pi parses commands for wheel movement, stopping, following, greetings, gestures, and sensor status.
- **Shows expressive states:** four cascaded MAX7219 8×8 LED matrices display eye and mouth animations, including neutral, listening, thinking, speaking, happy, sad, drowsy, sleepy, and blink states.
- **Performs greetings:** an ESP32 arm controller and PCA9685 drive the arm servos for a wave and timed handshake.
- **Supports remote supervision:** an owner-authorized Telegram bot provides dormant startup, activation controls, photos, robot commands, and security notifications.
- **Monitors indoor conditions:** a DHT22 reports temperature and humidity. An MQ-2 gas/smoke sensor is read through an ADS1115 ADC and can trigger Telegram alerts and a local buzzer.
- **Keeps conversational AI separate:** the Xiaozhi AI ESP32-S3 voice unit has no data connection to the Raspberry Pi controller.

## System at a glance

```mermaid
flowchart LR
    Cam[Camera Module 3] --> Pi[Raspberry Pi 5<br/>vision, voice, Telegram, monitoring]
    Mic[USB microphone] --> Pi
    Net[Telegram owner] <--> Pi
    Pi -->|USB serial · 115200 baud| Face[ESP32 #1<br/>MAX7219 face]
    Pi -->|USB serial · 115200 baud| Drive[ESP32 #2<br/>motor PWM]
    Drive --> Drivers[2 × BTS7960]
    Drivers --> Motors[4 × DC gear motors]
    Pi -->|USB serial · 115200 baud| Arms[ESP32 #3<br/>PCA9685 arms]
    Arms --> Servos[Arm servos]
    Range[4 × HC-SR04] --> Pi
    Env[DHT22 + MQ-2 / ADS1115] --> Pi
    Chat[ESP32-S3 · Xiaozhi AI<br/>standalone voice chatbox] -. no data link .- Pi
```

The diagram summarizes the supplied project documents. See [architecture notes](docs/architecture.md) and the [hardware overview](docs/hardware.md) for more detail.

## Hardware

| Subsystem | Reported build |
|---|---|
| Main controller | Raspberry Pi 5 with 8 GB RAM |
| Vision | Raspberry Pi Camera Module 3 (IMX708) |
| Voice I/O | USB microphone and Bluetooth speaker |
| Display | ESP32 DevKit #1 and four 8×8 MAX7219 matrices |
| Drive | ESP32 DevKit #2, two BTS7960 H-bridges, four Johnson 100 RPM DC gear motors |
| Obstacle sensing | Four HC-SR04 sensors at the front, rear, left, and right |
| Arms | ESP32 DevKit #3, PCA9685 I²C driver, four MG996R servos |
| Environment | DHT22, MQ-2, ADS1115 ADC, and local buzzer |
| Independent voice chat | ESP32-S3 Xiaozhi AI unit with I²S microphone and MAX98357A amplifier |

See [hardware and power notes](docs/hardware.md). Use the supplied report wiring tables for the exact pin assignments of your build.

## Software

The report describes Raspberry Pi OS 64-bit (Bookworm), Python 3.11+, Picamera2, OpenCV with YuNet and SFace, SpeechRecognition/PyAudio, Telegram Bot API integration, pyserial, and separate Arduino/ESP32 firmware. The optional v3.9 Python additions are listed in [requirements-v3_9.txt](wall-e-v2/requirements-v3_9.txt).

### Source snapshot status

The source archive is included under [wall-e-v2/](wall-e-v2/). It identifies itself as WALL-E v3.9 in its change notes. The archive does **not** contain every module imported by `wall_e_main.py`: in particular, `ai/speech.py` and `sensors/ultrasonic.py` are absent. Treat this as the supplied project snapshot, not a ready-to-flash release. Reconcile the missing modules and verify wiring, configuration, and safety behavior on the actual robot before operating it.

The starter archive’s runtime log was omitted because it contained personal names and timestamps. Local captures, enrolled faces, sensor calibration data, logs, and credentials are excluded from version control.

## Setup notes

This repository does not provide a complete, hardware-independent install procedure: the supplied requirements file lists only the v3.9 additions, and the source snapshot has the missing modules described above. The main project report and firmware notes contain the intended Raspberry Pi setup, device mappings, and wiring references.

When preparing a local device:

1. Use the report’s wiring and power tables for the exact hardware revision.
2. Install the Raspberry Pi and ESP32 dependencies for that device.
3. Put Telegram credentials in environment variables; never commit bot tokens or chat IDs.
4. Copy `wall-e-v2/firmware/secrets.example.h` to `secrets.h` on the ESP32 before compiling, then set unique local hotspot and access point credentials. The real `secrets.h` is ignored by Git. 5. Keep startup dormant and confirm the physical stop/kill switch works before enabling movement.
5. Keep camera images, enrolled face data, logs, Wi-Fi credentials, and MQ-2 calibration files on the robot, not in this public repository.

The supplied source configuration now defaults to **not including the Wi-Fi password** in Telegram’s online message. Review the remaining privacy and safety considerations in [validation and limitations](docs/validation.md).

## Validation status

The final report defines a **34-case** validation matrix and records **18 baseline cases verified, 16 still awaiting measurement, and no failures recorded** in that table. However, the presentation also contains an earlier slide claiming 33 cases and 32 passes, with a 70% unknown-face alert result. These summaries conflict. The repository uses the detailed final-report matrix as the current status and does not present an overall pass rate; consult [validation notes](docs/validation.md) and the included source documents.

Reported baseline observations include 10/10 forward/back and turn trials, 10/10 first-person lock, 10/10 greeting-wave trials, 3–4 hours of runtime, and zero USB dropouts during a 30-minute check. These are project-reported results, not independently reproduced here.

## Project documents

- [Architecture overview](docs/architecture.md)
- [Hardware and power notes](docs/hardware.md)
- [Validation, privacy, and limitations](docs/validation.md)
- [Extracted final report text](docs/reference-text/final-report.txt)
- [Extracted journal paper text](docs/reference-text/journal-paper.txt)
- [Extracted presentation text](docs/reference-text/presentation-text.txt)
- [Source changelog](wall-e-v2/CHANGES.md)

The project summaries and searchable text extracts above come from the supplied final report, journal paper, and presentation. The original PDFs and editable slide deck remain with the project owner.
## Safety and privacy

WALL-E is a mobile robot carrying a camera, microphone, motors, and moving arms. Keep people and pets clear during tests, use the physical kill switch, and supervise operation. The MQ-2 is a hobby sensor and **does not replace certified smoke, fire, or carbon-monoxide alarms**. Face recognition is local in the described design, but requested photos and security alerts are sent through Telegram; protect the Telegram account and local face database.

## Repository layout

```text
.
├── assets/                  # Real project photograph used on this page
├── docs/                    # Architecture, hardware, validation, original reports
└── wall-e-v2/               # Supplied Raspberry Pi and ESP32 source snapshot
```

## Acknowledgment

This repository organizes the WALL-E project materials supplied by its project team. Technical specifications and measured results are attributed to the included project report, paper, presentation, and source archive.
