"""
Lists every audio INPUT device with its number and name, and says which one WALL-E will use.
  python3 test_mic.py            list devices
  python3 test_mic.py record     also record 3 seconds from the chosen microphone and show the loudness (speak while it records)
When the number changes between runs (or when more USB devices are plugged in), set AUDIO_DEVICE_NAME in config.py to a word
from your microphone's name, for example  AUDIO_DEVICE_NAME = "USB PnP".
"""
import sys

import config as cfg
from hardware.audio_devices import input_devices, resolve_mic

devs = input_devices()
print("Audio input devices:")
for i, n in devs:
    print(f"  {i:2d}  {n}")
if not devs:
    print("  NONE - no microphone is detected at all (see: arecord -l, lsusb, dmesg | tail)")
    sys.exit(1)
idx = resolve_mic(cfg)
name = dict(devs).get(idx, "NOT A RECORDING DEVICE")
print(f"\nWALL-E will use device {idx}: {name}")
if idx not in dict(devs):
    print("  -> that number is not a microphone any more. Set AUDIO_DEVICE_NAME in config.py (a word from the right name above).")
if len(sys.argv) > 1 and sys.argv[1] == "record":
    import numpy as np
    import sounddevice as sd
    print("Recording 3 s - speak now ...")
    rec = sd.rec(int(3 * 16000), samplerate=16000, channels=1, dtype="int16", device=idx)
    sd.wait()
    level = int(np.abs(rec).mean())
    print(f"average level {level}  ->  {'OK, the microphone hears sound' if level > 30 else 'almost silence: wrong device, muted or unplugged'}")
