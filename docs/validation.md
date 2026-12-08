# Validation, privacy, and limitations

## What the supplied documents report

The final project report’s Table 8.1 describes a 34-case matrix across six subsystems:

| Subsystem | Planned | Baseline verified | Awaiting record |
|---|---:|---:|---:|
| Motion and voice (wheels/arms) | 5 | 3 | 2 |
| Face recognition and follow-me | 8 | 8 | 0 |
| Arm gestures and LED expressions | 5 | 3 | 2 |
| Telegram automation and security | 6 | 0 | 6 |
| DHT22 and MQ-2 alerts | 5 | 1 | 4 |
| Xiaozhi chatbox and reliability | 5 | 3 | 2 |
| **Total** | **34** | **18** | **16** |

The same report records no failed cases in that table. The journal paper says 18 baseline tests had been verified and 16 remained pending. The presentation contains a different, apparently earlier summary: 33 cases, 32 passes, and 70% accuracy for one unknown-face alert test. Because these totals conflict, this repository preserves the detailed 34-case report table as the current documented matrix and does not claim a reconciled aggregate success rate.

Examples of baseline results reported in project documents include:

- Forward/back and left/right motion: 10/10 trials.
- First registered-person lock: 10/10.
- Greeting wave: 10/10.
- Follow distance band: 0.68–1.37 m.
- USB stability: zero device dropouts in 30 minutes.
- Battery runtime: 3–4 hours.
- Pi temperature under vision load: below 80 °C.

These are source-reported results. No hardware tests were run while preparing this repository.

## Limitations from the project paper/report

- Pi speech-to-text and Xiaozhi AI dialogue require Wi-Fi/Internet in the described setup; offline speech recognition is future work.
- Ultrasonic readings can be unreliable around soft curtains or angled surfaces.
- The drive base is open-loop and has no wheel encoders or IMU, so long runs can drift.
- The camera is fixed horizontally and does not tilt for users at different heights.
- The MQ-2 is an uncalibrated/low-cost hobby gas indicator, not a certified life-safety instrument. Keep certified smoke, fire, and CO alarms installed.
- Sixteen cases in the paper’s 34-test matrix still await final live measurement.

## Privacy and safe publication

- Face detection/recognition is described as local on the Raspberry Pi. Enrolled portraits and captures should remain local to the robot and out of public Git history.
- Telegram photo alerts leave the device. Protect the owner’s Telegram account and use a private chat.
- The source archive’s sample runtime log contained personal names and timestamps; it is intentionally excluded.
- The source configuration default that included the Wi-Fi password in Telegram’s startup message has been changed to opt out. Review any other network disclosure before enabling the bot.
- Store Telegram bot tokens and chat IDs in environment variables. Do not commit them.
- Test motors and moving arms with the chassis raised or otherwise secured, supervise the robot, and use the physical emergency kill switch.
