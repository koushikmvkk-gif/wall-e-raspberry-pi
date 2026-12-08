"""
Live DHT22 + MQ-2 readings in the terminal.     python3 test_env_sensors.py            (Ctrl+C to quit)
                                                python3 test_env_sensors.py calibrate   (clean air! learns the MQ-2 reference)
Stop wall_e_main.py first (the DHT pin and the I2C sensor are used by one program at a time).
"""
import sys
import time

import config as cfg
from monitoring.env_sensors import EnvSensors

env = EnvSensors().start()
if len(sys.argv) > 1 and sys.argv[1] == "calibrate":
    print("Warming up and sampling clean air for 20 s ...")
    time.sleep(8)
    print(env.calibrate()[1])
    sys.exit(0)
print("Reading ... (the MQ-2 needs ~2 min to warm up; DHT22 updates every 3 s)\n")
try:
    while True:
        time.sleep(3)
        s = env.snapshot()
        print(time.strftime("%H:%M:%S"), "|", env.report().replace("\n", " | "))
        if s["volts"] is not None:
            print(f"          raw: ADS volts {s['volts']:.3f} V (after divider-correction)  Rs {s['rs_kohm']:.1f} kOhm  R0 {s['r0_kohm']}")
        if s["mq_error"] or s["dht_error"]:
            print("          problems:", s["mq_error"], s["dht_error"])
except KeyboardInterrupt:
    env.stop()
