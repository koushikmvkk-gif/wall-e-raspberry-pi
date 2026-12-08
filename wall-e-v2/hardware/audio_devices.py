"""
USB microphone selection by NAME instead of a fixed number.

The index in config.AUDIO_DEVICE (e.g. 1) is just the position of the microphone in the list of audio devices. It changes when
other USB devices are plugged in or enumerate in a different order (webcam microphone, USB sound card, ...). So with everything
connected the program may listen to the wrong device. Set config.AUDIO_DEVICE_NAME to a word from the microphone's name and the
right index is looked up at every start.
"""
import logging

logger = logging.getLogger(__name__)


def input_devices():
    """-> [(index, name)] of every audio device that can record."""
    out = []
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        try:
            for i in range(pa.get_device_count()):
                d = pa.get_device_info_by_index(i)
                if d.get("maxInputChannels", 0) > 0:
                    out.append((i, d["name"]))
        finally:
            pa.terminate()
        return out
    except Exception:
        pass
    try:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                out.append((i, d["name"]))
    except Exception as e:
        logger.warning(f"Cannot list audio devices: {e}")
    return out


def resolve_mic(cfg):
    """If cfg.AUDIO_DEVICE_NAME is set, point cfg.AUDIO_DEVICE at the matching input device."""
    name = (getattr(cfg, "AUDIO_DEVICE_NAME", "") or "").strip().lower()
    if not name:
        return getattr(cfg, "AUDIO_DEVICE", None)
    devs = input_devices()
    for idx, dev_name in devs:
        if name in dev_name.lower():
            if idx != cfg.AUDIO_DEVICE:
                logger.info(f"Microphone '{dev_name}' is device {idx} (config said {cfg.AUDIO_DEVICE}) - using {idx}")
            cfg.AUDIO_DEVICE = idx
            return idx
    logger.warning(f"No microphone with '{name}' in its name. Input devices: {devs}. Keeping AUDIO_DEVICE = {cfg.AUDIO_DEVICE}")
    return cfg.AUDIO_DEVICE
