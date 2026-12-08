# Hardware and power overview

This summary is transcribed from the supplied final project report and presentation. Refer to the wiring tables in the full report before connecting hardware; pin mappings and power rails are build-specific.

## Main components

| Quantity | Component | Role |
|---:|---|---|
| 1 | Raspberry Pi 5, 8 GB | Central control, local vision, voice parsing, remote messaging, environment monitoring |
| 1 | 64 GB microSD card | Raspberry Pi OS, models, and local robot data |
| 1 | Raspberry Pi Camera Module 3 (IMX708) | Face recognition, follow-me, and requested/security photos |
| 1 each | USB microphone; Bluetooth speaker | Pi voice input and spoken output |
| 3 | ESP32 DevKit boards | LED face, wheel motor PWM, and arm control |
| 1 | ESP32-S3 Xiaozhi AI chatbox | Standalone conversational voice unit |
| 4 | MAX7219 8×8 LED matrix modules | Two eyes and a 16×8 animated mouth |
| 2 | BTS7960 H-bridge motor drivers | Left and right motor channels |
| 4 | Johnson 100 RPM DC gear motors | Four-wheel differential-drive chassis |
| 4 | HC-SR04 ultrasonic sensors | Front/rear/left/right obstacle sensing |
| 4 | MG996R metal-gear servos | Dual-arm articulation for greeting gestures |
| 1 | PCA9685 16-channel PWM driver | Servo pulse generation for the arm unit |
| 1 each | DHT22; MQ-2; ADS1115 | Temperature/humidity and gas/smoke indication |
| 1 | Local buzzer | Audible local alert |

The report’s cost summary gives **INR 39,600** for the complete build. Prices are historical project figures.

## Controller links

- Raspberry Pi to ESP32 boards: USB serial, 115200 baud.
- ESP32 #3 to PCA9685: I²C; the paper reports address 0x40.
- Raspberry Pi to ADS1115: I²C, address 0x48.
- Four ultrasonic sensors and the DHT22: Raspberry Pi GPIO as mapped in the report.

## Power distribution described in the report

The report describes a 12 V battery pack with BMS for the motor drivers, a dedicated 5 V / 5 A buck converter for the Pi and sensor/USB loads, and a separate 6 V / 10 A rail for the servo supply. Grounds are bonded together. The ESP32-S3 chatbox has a separate filtered 5 V branch and no data cable to the Pi.

**Do not power motors or servos from Raspberry Pi 5 V or ESP32 pins.** Use the report’s fuse, kill switch, converter, and common-ground details for the exact build. Check voltage levels and wiring before powering the system.
