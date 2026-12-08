"""
Temperature / humidity (DHT22) and air quality / harmful gas (MQ-2).

DHT22 : data pin on BCM GPIO config.DHT_PIN_NAME (default "D6" = GPIO 6, physical pin 31).
MQ-2  : the Pi has NO analog input, so the module's analog pin AO goes to an ADS1115 (I2C, address 0x48, channel A0).
        Optionally the module's digital pin DO can also go to a GPIO (config.MQ2_DO_PIN) as a second, hardware alarm.

How the air quality is worked out (MQ-2 is a heated metal-oxide sensor, so this is an ESTIMATE, not a lab instrument):
    Rs    = RL * (Vcc - Vout) / Vout              sensor resistance from the measured voltage
    ratio = Rs / R0                               R0 = Rs in clean air / 9.83   (learned once, stored in data/mq2_r0.json)
    clean air -> ratio ~ 9.8 ;  the more smoke / LPG / CO, the SMALLER the ratio gets
    ppm   = 10 ** ((log10(ratio) - y0) / slope + 2.3)   (log-log curves read from the datasheet, 200 ppm = 2.3 in log10)
The alarm uses the ratio (config.GAS_ALERT_RATIO), which is more reliable than the ppm numbers.
"""
import json
import logging
import math
import os
import statistics
import threading
import time

import config as cfg

logger = logging.getLogger(__name__)

# datasheet curve fits: (x0 = log10(200 ppm), y0 = log10(Rs/R0 at 200 ppm), slope)
MQ2_CURVES = {"lpg": (2.3, 0.21, -0.47), "co": (2.3, 0.72, -0.34), "smoke": (2.3, 0.53, -0.44)}
QUALITY_ICON = {"Good": "🟢", "Moderate": "🟡", "Poor": "🟠", "Hazardous": "🔴"}


def ppm_from_ratio(ratio, gas):
    x0, y0, slope = MQ2_CURVES[gas]
    ratio = max(ratio, 0.05)
    return min(10 ** ((math.log10(ratio) - y0) / slope + x0), 10000.0)   # the curves are only valid up to ~10000 ppm


def quality_from_ratio(ratio, bands=None):
    for limit, name in (bands or cfg.AIR_BANDS):
        if ratio >= limit:
            return name
    return "Hazardous"


class ADS1115:
    """Minimal single-shot ADS1115 driver on smbus2 (no other library needed)."""

    REG_CONV, REG_CONFIG = 0x00, 0x01

    def __init__(self, bus=1, addr=0x48, channel=0, bus_obj=None):
        if bus_obj is None:
            from smbus2 import SMBus
            bus_obj = SMBus(bus)
        self.bus, self.addr, self.channel = bus_obj, addr, channel
        # OS=1 start | MUX = AINx vs GND | PGA = +-4.096 V | single-shot | 128 SPS | comparator off   (A0 -> 0xC383)
        self.config = 0x8000 | ((0x4 + channel) << 12) | (0x1 << 9) | 0x0100 | (0x4 << 5) | 0x0003
        self.lsb = 4.096 / 32768.0

    def read_volts(self):
        self.bus.write_i2c_block_data(self.addr, self.REG_CONFIG, [self.config >> 8, self.config & 0xFF])
        for _ in range(20):                                   # conversion takes ~8 ms
            time.sleep(0.004)
            hi, lo = self.bus.read_i2c_block_data(self.addr, self.REG_CONFIG, 2)
            if hi & 0x80:
                break
        hi, lo = self.bus.read_i2c_block_data(self.addr, self.REG_CONV, 2)
        raw = (hi << 8) | lo
        if raw & 0x8000:
            raw -= 65536
        return raw * self.lsb

    def close(self):
        try:
            self.bus.close()
        except Exception:
            pass


class EnvSensors:
    """Background readers for the DHT22 and the MQ-2. Same small interface the old monitor had (start/stop/summary)."""

    def __init__(self, dht_factory=None, ads=None):
        self._lock = threading.Lock()
        self._running = False
        self.on_info = None                     # callable(str): set by the main program (Telegram + terminal)
        # DHT22
        self.temp_c = self.humidity = None
        self.dht_ts = 0.0
        self.dht_error = ""
        self._dht = None
        self._dht_factory = dht_factory
        # MQ-2
        self.ads = ads
        self.do_dev = None
        self.mq_error = ""
        self.volts = self.rs = self.ratio = None
        self.mq_ts = 0.0
        self.do_active = None
        self.r0 = float(getattr(cfg, "MQ2_R0_KOHM", 0) or 0) or None
        self.r0_source = "config" if self.r0 else ""
        self.started_at = time.time()
        self._load_r0()
        self._threads = []
        self._auto_tries, self._auto_last = 0, 0.0

    # ------------------------------------------------------------------ start / stop
    def start(self):
        self._running = True
        self.started_at = time.time()
        if getattr(cfg, "DHT_ENABLED", True):
            self._threads.append(threading.Thread(target=self._dht_loop, name="dht22", daemon=True))
        if getattr(cfg, "MQ2_ENABLED", True):
            self._threads.append(threading.Thread(target=self._mq_loop, name="mq2", daemon=True))
        if getattr(cfg, "ENV_LOG_SEC", 0):
            self._threads.append(threading.Thread(target=self._log_loop, name="env-log", daemon=True))
        for t in self._threads:
            t.start()
        return self

    def stop(self):
        self._running = False
        try:
            if self._dht is not None:
                self._dht.exit()
        except Exception:
            pass
        if self.ads:
            self.ads.close()

    # ------------------------------------------------------------------ DHT22
    def _open_dht(self):
        if self._dht_factory:
            return self._dht_factory()
        import board
        import adafruit_dht
        pin = getattr(board, cfg.DHT_PIN_NAME)
        cls = adafruit_dht.DHT11 if str(getattr(cfg, "DHT_TYPE", "DHT22")).upper() == "DHT11" else adafruit_dht.DHT22
        try:
            return cls(pin, use_pulseio=False)
        except TypeError:
            return cls(pin)

    def _dht_loop(self):
        period = max(2.5, float(getattr(cfg, "DHT_READ_SEC", 3.0)))     # the DHT22 cannot be read faster than every 2 s
        fails = 0
        while self._running:
            try:
                if self._dht is None:
                    self._dht = self._open_dht()
                t, h = self._dht.temperature, self._dht.humidity
                if t is not None and h is not None and -40 <= t <= 80 and 0 <= h <= 100:
                    with self._lock:
                        self.temp_c, self.humidity, self.dht_ts, self.dht_error = float(t), float(h), time.time(), ""
                    fails = 0
            except RuntimeError as e:                                    # normal: the DHT misses a read now and then
                fails += 1
                if fails >= 10:
                    self.dht_error = str(e)[:80]
            except Exception as e:                                       # real problem (pin busy, wiring): reopen
                fails += 1
                self.dht_error = f"{type(e).__name__}: {e}"[:100]
                try:
                    if self._dht is not None:
                        self._dht.exit()
                except Exception:
                    pass
                self._dht = None
                if fails in (1, 10):
                    logger.error(f"DHT22 problem: {self.dht_error}")
                time.sleep(5)
            time.sleep(period)

    # ------------------------------------------------------------------ MQ-2
    def _open_mq(self):
        if self.ads is None and getattr(cfg, "MQ2_ADS_ENABLED", True):
            try:
                self.ads = ADS1115(getattr(cfg, "I2C_BUS", 1), getattr(cfg, "MQ2_ADS_ADDR", 0x48),
                                   getattr(cfg, "MQ2_ADS_CHANNEL", 0))
                self.ads.read_volts()
                self.mq_error = ""
            except Exception as e:
                self.mq_error = f"ADS1115 not answering ({type(e).__name__}: {e})"[:120]
                logger.error(f"MQ-2: {self.mq_error}  (I2C enabled? wiring: SDA GPIO2, SCL GPIO3, address 0x48)")
                self.ads = None
        pin = getattr(cfg, "MQ2_DO_PIN", None)
        if pin is not None and self.do_dev is None:
            try:
                from gpiozero import DigitalInputDevice
                active_low = getattr(cfg, "MQ2_DO_ACTIVE_LOW", True)
                self.do_dev = DigitalInputDevice(pin, pull_up=None, active_state=not active_low)
            except Exception as e:
                logger.error(f"MQ-2 digital pin GPIO{pin} unavailable: {e}")
                self.do_dev = None

    def _volts_to_rs(self, v_ads):
        ratio_div = getattr(cfg, "MQ2_DIVIDER_R2_K", 200.0) / (
            getattr(cfg, "MQ2_DIVIDER_R1_K", 100.0) + getattr(cfg, "MQ2_DIVIDER_R2_K", 200.0))
        vout = v_ads / ratio_div
        vcc = getattr(cfg, "MQ2_VCC", 5.0)
        if vout < 0.02 or vout >= vcc - 0.02:
            return vout, None                                            # open wire / short: not a real reading
        return vout, getattr(cfg, "MQ2_RL_KOHM", 5.0) * (vcc - vout) / vout

    def _sample_rs(self, n=5):
        vals, volts = [], []
        for _ in range(n):
            v, rs = self._volts_to_rs(self.ads.read_volts())
            volts.append(v)
            if rs:
                vals.append(rs)
            time.sleep(0.02)
        return (statistics.median(volts), statistics.median(vals) if vals else None)

    def _mq_loop(self):
        errors = 0
        while self._running:
            try:
                self._open_mq()
                v = rs = None
                if self.ads is not None:
                    v, rs = self._sample_rs()
                    errors = 0
                do = bool(self.do_dev.is_active) if self.do_dev is not None else None
                ratio = (rs / self.r0) if (rs and self.r0) else None
                with self._lock:
                    self.volts, self.rs, self.ratio, self.do_active, self.mq_ts = v, rs, ratio, do, time.time()
                    if self.ads is not None:
                        self.mq_error = "" if rs else "MQ-2 wire loose? (voltage out of range)"
                if (self.r0 is None and rs and self.warmup_left() <= 0 and self._auto_tries < 3
                        and time.time() - self._auto_last > 60):
                    self._auto_tries += 1                                # first start ever: learn clean air (max 3 tries)
                    self._auto_last = time.time()
                    ok, msg = self.calibrate()
                    if self.on_info and (ok or self._auto_tries >= 3):
                        self.on_info(("🧪 MQ-2 first-time calibration done in the air around me.\n" + msg +
                                      "\nIf the air was NOT clean, move me outside and send /calibrate.") if ok else
                                     "❌ MQ-2 could not be calibrated automatically: " + msg + " Send /calibrate to retry.")
            except Exception as e:
                errors += 1
                self.mq_error = f"{type(e).__name__}: {e}"[:100]
                if errors in (1, 20):
                    logger.error(f"MQ-2 read error: {self.mq_error}")
                try:
                    if self.ads:
                        self.ads.close()
                except Exception:
                    pass
                self.ads = None
                time.sleep(3)
            time.sleep(1.0)

    # ------------------------------------------------------------------ calibration
    def _r0_path(self):
        return getattr(cfg, "MQ2_CALIBRATION_FILE", os.path.join(cfg.BASE_DIR, "data", "mq2_r0.json"))

    def _load_r0(self):
        if self.r0:
            return
        try:
            with open(self._r0_path()) as f:
                d = json.load(f)
            if d.get("r0_kohm", 0) > 0:
                self.r0, self.r0_source = float(d["r0_kohm"]), "saved " + d.get("when", "")
        except Exception:
            pass

    def warmup_left(self):
        return max(0.0, getattr(cfg, "MQ2_WARMUP_SEC", 120) - (time.time() - self.started_at))

    def calibrate(self, seconds=20):
        """Learn R0 from the CURRENT air (must be clean). Blocks for `seconds`. -> (ok, message)"""
        if self.ads is None:
            return False, "MQ-2 analog input (ADS1115) is not available, nothing to calibrate."
        samples, end = [], time.time() + seconds
        while time.time() < end:
            try:
                _, rs = self._sample_rs(3)
            except Exception as e:
                return False, f"Reading failed: {e}"
            if rs:
                samples.append(rs)
            time.sleep(0.5)
        if len(samples) < 5:
            return False, "Not enough valid readings (check the MQ-2 wiring)."
        rs_clean = statistics.median(samples)
        r0 = rs_clean / getattr(cfg, "MQ2_CLEAN_AIR_RATIO", 9.83)
        with self._lock:
            self.r0, self.r0_source = r0, "just calibrated"
        try:
            os.makedirs(os.path.dirname(self._r0_path()), exist_ok=True)
            with open(self._r0_path(), "w") as f:
                json.dump({"r0_kohm": r0, "rs_clean_kohm": rs_clean, "when": time.strftime("%Y-%m-%d %H:%M")}, f)
        except Exception as e:
            logger.warning(f"Could not save the calibration: {e}")
        warm = ""
        if self.warmup_left() > 0 or time.time() - self.started_at < 600:
            warm = " (sensor is still warming up - for best accuracy calibrate again after ~10 minutes of power)"
        return True, f"Clean-air reference saved: R0 = {r0:.1f} kOhm{warm}"

    # ------------------------------------------------------------------ results
    def snapshot(self):
        with self._lock:
            t, h, dts = self.temp_c, self.humidity, self.dht_ts
            v, rs, ratio, do, mts = self.volts, self.rs, self.ratio, self.do_active, self.mq_ts
        now = time.time()
        dht_ok = t is not None and now - dts < 60
        mq_fresh = now - mts < 15
        warm = self.warmup_left()
        have_ratio = ratio is not None and mq_fresh
        snap = {
            "temp_c": t if dht_ok else None, "humidity": h if dht_ok else None, "dht_ok": dht_ok,
            "dht_error": self.dht_error, "mq_error": self.mq_error,
            "volts": v, "rs_kohm": rs, "r0_kohm": self.r0, "ratio": ratio if have_ratio else None,
            "calibrated": self.r0 is not None, "warming_up_sec": warm, "do_active": do if mq_fresh else None,
            "ppm": None, "quality": None, "gas_hazard": False, "gas_clear": True,
        }
        if have_ratio:
            snap["ppm"] = {g: ppm_from_ratio(ratio, g) for g in MQ2_CURVES}
            snap["quality"] = quality_from_ratio(ratio)
            snap["gas_hazard"] = ratio <= cfg.GAS_ALERT_RATIO
            snap["gas_clear"] = ratio >= cfg.GAS_CLEAR_RATIO
        if snap["do_active"]:
            snap["gas_hazard"], snap["gas_clear"] = True, False
            snap["quality"] = snap["quality"] or "Hazardous"
        if warm > 0:                                   # a cold MQ-2 gives meaningless numbers: no alarms while it heats
            snap["gas_hazard"], snap["gas_clear"] = False, True
        return snap

    def report(self):
        s = self.snapshot()
        lines = []
        if s["dht_ok"]:
            lines.append(f"🌡 Temperature: {s['temp_c']:.1f} °C")
            lines.append(f"💧 Humidity: {s['humidity']:.0f} %")
        else:
            lines.append("🌡 Temperature / humidity: no reading from the DHT22" + (f" ({s['dht_error']})" if s["dht_error"] else ""))
        if s["quality"]:
            icon = QUALITY_ICON.get(s["quality"], "")
            extra = f" (gas ratio {s['ratio']:.1f}, clean air ≈ 9.8)" if s["ratio"] is not None else ""
            lines.append(f"🌫 Air quality: {icon} {s['quality']}{extra}")
            if s["ppm"]:
                p = s["ppm"]
                lines.append(f"   ≈ LPG {p['lpg']:.0f} ppm · CO {p['co']:.0f} ppm · smoke {p['smoke']:.0f} ppm (rough estimate)")
        elif s["mq_error"]:
            lines.append(f"🌫 Air quality: MQ-2 problem - {s['mq_error']}")
        else:
            lines.append("🌫 Air quality: no reading yet")
        if s["warming_up_sec"] > 0:
            lines.append(f"   ⏳ MQ-2 is warming up ({s['warming_up_sec']:.0f} s left) - readings are unreliable until then")
        elif not s["calibrated"]:
            lines.append("   ⚠ MQ-2 not calibrated yet (send /calibrate in clean air)")
        if s["do_active"]:
            lines.append("   ⚠ MQ-2 digital pin is signalling GAS")
        return "\n".join(lines)

    def summary(self):
        """One spoken sentence (voice command)."""
        s = self.snapshot()
        parts = []
        if s["dht_ok"]:
            parts.append(f"The temperature is {s['temp_c']:.0f} degrees Celsius and the humidity is {s['humidity']:.0f} percent")
        if s["quality"]:
            parts.append(f"the air quality is {s['quality'].lower()}")
        if not parts:
            return "I cannot read my sensors right now."
        return ", and ".join(parts) + "."

    def _log_loop(self):
        period = getattr(cfg, "ENV_LOG_SEC", 60)
        while self._running:
            time.sleep(period)
            logger.info("Environment | " + self.report().replace("\n", " | "))
