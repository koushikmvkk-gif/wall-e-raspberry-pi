# WALL-E system architecture

## Control and processing split

The system separates high-level perception and coordination from timing-sensitive hardware control.

| Unit | Responsibilities | Link |
|---|---|---|
| Raspberry Pi 5 (8 GB) | Face detection/recognition, follow-me logic, voice command parsing, Telegram communication, DHT22/MQ-2 monitoring, coordination and logging | Main computer |
| ESP32 #1 | Four cascaded MAX7219 matrices; eyes, mouth, expression states, blinking | USB serial |
| ESP32 #2 | 20 kHz PWM for left and right drive channels | USB serial to Pi; BTS7960 H-bridges to motors |
| ESP32 #3 | PCA9685-controlled arm gestures | USB serial to Pi; I²C to PCA9685 |
| ESP32-S3 Xiaozhi AI unit | Independent open-ended voice chatbox | Standalone; no data link to the Pi |

## Data paths

- The Camera Module 3 feeds the Pi’s local YuNet face detection and SFace matching pipeline.
- The USB microphone feeds the Pi voice command path. A Bluetooth speaker provides project voice output.
- The Pi sends device commands over USB serial at 115200 baud to the face, motion, and arm ESP32 boards.
- Four HC-SR04 sensors provide front, rear, left, and right distance readings for the reported 20 cm motion guard.
- The DHT22 is read through a Raspberry Pi GPIO. The MQ-2 analog signal is read through an ADS1115 at I²C address 0x48; the project describes clean-air R0 calibration and Rs/R0 alert thresholds.
- Telegram commands and photos are restricted to the configured owner chat ID in the described implementation. Startup is intended to remain dormant until an explicit activation command.

## Operating states

The project describes a dormant startup state, explicit activation/deactivation, command execution, and an emergency stop path. The voice/Telegram stop commands and physical kill switch are safety controls; confirm these on the assembled hardware before enabling motion.

## Source and specification note

This diagram and summary follow the supplied final report and presentation. The source ZIP is labeled v3.9 in its changelog but is incomplete: `wall_e_main.py` imports `ai/speech.py` and `sensors/ultrasonic.py`, which are absent from the archive. Some behavior in the report may therefore describe the intended or assembled project rather than code that can be verified from this snapshot.
