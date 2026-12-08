"""Terminal console: type the same commands as in Telegram (activate, status, temp, hi, follow, stop, photo ...)."""
import logging
import sys
import threading

from monitoring.capture import save_jpeg
from remote.telegram_bot import Reply

logger = logging.getLogger(__name__)


class TerminalConsole(threading.Thread):
    def __init__(self, commands):
        super().__init__(name="terminal-console", daemon=True)
        self.commands = commands
        self.reply = Reply(self._text, self._photo)

    @staticmethod
    def _text(s, html=False):
        if html:
            from remote.telegram_bot import strip_html
            s = strip_html(s)
        print("\n" + s + "\n", flush=True)

    @staticmethod
    def _photo(jpg, caption=""):
        path = save_jpeg(jpg, "terminal")
        print(f"\n{caption}\n(picture saved: {path})\n", flush=True)

    def run(self):
        print("\nWALL-E terminal ready. Type  activate  to wake it up,  help  for all commands.\n", flush=True)
        while True:
            try:
                line = sys.stdin.readline()
            except Exception:
                return
            if not line:                       # stdin closed (service / no terminal)
                return
            line = line.strip()
            if line:
                try:
                    self.commands.handle(line, self.reply)
                except Exception as e:
                    logger.exception(f"Console command error: {e}")
