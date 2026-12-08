# WALL-E v3.9 source snapshot

This folder contains the Raspberry Pi Python code and ESP32 sketches extracted from the supplied `wall-e-v3_9.zip` archive. The archive’s original folder name was `wall-e-v2`; its `CHANGES.md` labels its latest notes as v3.9.

This is a project snapshot, not a release package. The archive omits modules imported by `wall_e_main.py`, including `ai/speech.py` and `sensors/ultrasonic.py`. The supplied `requirements-v3_9.txt` lists v3.9 additions only, not a complete environment lockfile.

See the repository [README](../README.md), [hardware notes](../docs/hardware.md), and [validation notes](../docs/validation.md). The original project report, paper, and presentation are under `docs/references/`.

Runtime logs, enrolled face data, captures, credentials, and MQ-2 calibration files are intentionally not included.
