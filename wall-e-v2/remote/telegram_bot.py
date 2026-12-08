"""
Telegram bridge (plain Bot API over HTTPS with `requests`, no extra library).

  * SENDING  : a background thread with a queue. If the network is not up yet (just powered on) it keeps retrying,
               so the "I am online" message arrives as soon as WiFi connects. Alerts are never blocked by commands.
  * RECEIVING: long polling in another thread. ONLY messages from your chat id are obeyed; every other chat is
               ignored (and logged, which is also how you can find your own chat id).
  * Commands that were sent while WALL-E was switched off are NOT executed when it starts (backlog is dropped),
    and messages older than TELEGRAM_MAX_AGE_SEC are ignored, so an old "follow me" can never start the robot by surprise.
"""
import html
import json
import logging
import queue
import re
import threading
import time

import requests

import config as cfg

logger = logging.getLogger(__name__)

PLACEHOLDERS = {"", "PASTE_BOT_TOKEN_HERE", "PASTE_CHAT_ID_HERE", "none", "None"}


def telegram_configured():
    tok = str(getattr(cfg, "TELEGRAM_BOT_TOKEN", "")).strip()
    cid = str(getattr(cfg, "TELEGRAM_CHAT_ID", "")).strip()
    return bool(getattr(cfg, "TELEGRAM_ENABLED", False)) and tok not in PLACEHOLDERS and cid not in PLACEHOLDERS


class TelegramError(Exception):
    def __init__(self, status, description):
        super().__init__(f"HTTP {status}: {description}")
        self.status, self.description = status, description


def strip_html(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text))


class Reply:
    """What a command handler uses to answer (same interface for Telegram and for the terminal)."""

    def __init__(self, text_fn, photo_fn):
        self._t, self._p = text_fn, photo_fn

    def text(self, s, html=False):
        self._t(s, html)

    def photo(self, jpg, caption=""):
        self._p(jpg, caption)


class TelegramBridge:
    def __init__(self, token, chat_id, api_base=None, poll_timeout=None):
        self.token = str(token).strip()
        self.chat_id = str(chat_id).strip()
        base = (api_base or getattr(cfg, "TELEGRAM_API_BASE", "https://api.telegram.org")).rstrip("/")
        self.url = f"{base}/bot{self.token}"
        self.poll_timeout = poll_timeout or getattr(cfg, "TELEGRAM_POLL_TIMEOUT", 25)
        self.max_age = getattr(cfg, "TELEGRAM_MAX_AGE_SEC", 120)
        self.keyboard = None                   # set by the command centre (reply keyboard buttons)
        self.commands_menu = []                # [("activate", "wake WALL-E"), ...]
        self._q = queue.Queue()
        self._running = True
        self._session = requests.Session()
        self._handler = None
        self._seen_strangers = {}
        self.sent = 0
        self._sender = threading.Thread(target=self._send_loop, name="telegram-send", daemon=True)
        self._sender.start()
        self._poller = None

    # ------------------------------------------------------------------ low level
    def _call(self, method, data=None, files=None, timeout=20):
        try:
            r = self._session.post(f"{self.url}/{method}", data=data, files=files, timeout=timeout)
        except requests.RequestException as e:
            raise ConnectionError(str(e).replace(self.token, "<token>")) from None
        try:
            j = r.json()
        except ValueError:
            raise TelegramError(r.status_code, r.text[:120])
        if not j.get("ok"):
            raise TelegramError(j.get("error_code", r.status_code), j.get("description", "?"))
        return j["result"]

    def get_me(self):
        return self._call("getMe")

    # ------------------------------------------------------------------ sending (queued)
    def send_text(self, text, html_mode=False, keyboard=True, ttl=600):
        """Queue a message. ttl = how long to keep retrying when the network is down."""
        self._q.put({"kind": "text", "text": text, "html": html_mode, "kb": keyboard, "deadline": time.time() + ttl})

    def send_lazy(self, builder, html_mode=True, keyboard=True, ttl=600):
        """The text is built at the moment of sending (so the Wi-Fi/IP facts are the ones of that moment)."""
        self._q.put({"kind": "text", "text": builder, "html": html_mode, "kb": keyboard, "deadline": time.time() + ttl})

    def send_photo(self, jpg, caption="", ttl=600):
        self._q.put({"kind": "photo", "jpg": jpg, "caption": caption[:1000], "deadline": time.time() + ttl})

    def send_now(self, text, timeout=4):
        """Blocking single attempt (used for the 'shutting down' message). Never raises."""
        try:
            self._call("sendMessage", {"chat_id": self.chat_id, "text": text}, timeout=timeout)
        except Exception as e:
            logger.warning(f"Telegram send_now failed: {e}")

    def _deliver(self, item):
        if item["kind"] == "photo":
            self._call("sendPhoto", {"chat_id": self.chat_id, "caption": item["caption"]},
                       files={"photo": ("wall-e.jpg", item["jpg"], "image/jpeg")}, timeout=45)
            return
        text = item["text"]() if callable(item["text"]) else item["text"]
        extra = {}
        if item.get("kb") and self.keyboard:
            extra["reply_markup"] = json.dumps(self.keyboard)
        chunks, cur = [], ""
        for line in text.split("\n"):
            if len(cur) + len(line) + 1 > 3800:
                chunks.append(cur)
                cur = ""
            cur += line + "\n"
        chunks.append(cur)
        for c in chunks:
            c = c.rstrip("\n")
            if not c:
                continue
            data = {"chat_id": self.chat_id, "text": c, **extra}
            if item["html"]:
                data["parse_mode"] = "HTML"
            try:
                self._call("sendMessage", data)
            except TelegramError as e:
                if item["html"] and e.status == 400 and "parse" in e.description.lower():
                    data.pop("parse_mode")
                    data["text"] = strip_html(c)
                    self._call("sendMessage", data)           # bad markup: send it as plain text instead
                else:
                    raise

    def _send_loop(self):
        while self._running:
            try:
                item = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            delay, warned = 2.0, False
            while self._running:
                try:
                    self._deliver(item)
                    self.sent += 1
                    break
                except TelegramError as e:
                    if e.status == 429:                        # slow down
                        time.sleep(5)
                    elif e.status in (401, 404):
                        logger.error("Telegram: the bot token is wrong or revoked (get a new one from @BotFather)")
                        break
                    elif e.status == 400 and "chat not found" in e.description.lower():
                        logger.error("Telegram: chat not found - open your bot in Telegram and press START, "
                                     "then check TELEGRAM_CHAT_ID (python3 test_telegram.py finds it)")
                        break
                    elif e.status >= 500:
                        time.sleep(delay)
                    else:
                        logger.error(f"Telegram send rejected: {e}")
                        break
                except Exception as e:                         # no network yet: keep trying
                    if not warned:
                        logger.info(f"Telegram: waiting for the network ({e})")
                        warned = True
                    time.sleep(delay)
                    delay = min(delay * 1.5, 15)
                if time.time() > item["deadline"]:
                    logger.warning("Telegram: gave up on a message (network down too long)")
                    break

    # ------------------------------------------------------------------ receiving
    def start_polling(self, handler):
        """handler(text, Reply) is called for every message of YOUR chat."""
        self._handler = handler
        if self.commands_menu:
            try:
                self._call("setMyCommands", {"commands": json.dumps(
                    [{"command": c, "description": d} for c, d in self.commands_menu])})
            except Exception as e:
                logger.info(f"Telegram: could not set the command menu ({e})")
        self._poller = threading.Thread(target=self._poll_loop, name="telegram-poll", daemon=True)
        self._poller.start()

    def _reply_for(self):
        return Reply(lambda s, h=False: self.send_text(s, html_mode=h, ttl=120),
                     lambda jpg, cap="": self.send_photo(jpg, cap, ttl=120))

    def _poll_loop(self):
        offset, dropped, backoff = None, False, 2
        drop = getattr(cfg, "TELEGRAM_DROP_BACKLOG", True)
        while self._running:
            try:
                if drop and not dropped:
                    ups = self._call("getUpdates", {"offset": -1, "timeout": 0})
                    if ups:
                        offset = ups[-1]["update_id"] + 1
                    dropped = True
                    logger.info("Telegram: listening for commands")
                    continue
                params = {"timeout": self.poll_timeout, "allowed_updates": json.dumps(["message"])}
                if offset is not None:
                    params["offset"] = offset
                ups = self._call("getUpdates", params, timeout=self.poll_timeout + 10)
                backoff = 2
            except TelegramError as e:
                if e.status == 409:
                    logger.error("Telegram: another program is reading this bot's messages (same token on two "
                                 "devices?). Retrying in 15 s.")
                    time.sleep(15)
                elif e.status in (401, 404):
                    logger.error("Telegram: the bot token is wrong or revoked")
                    time.sleep(60)
                else:
                    logger.warning(f"Telegram poll error: {e}")
                    time.sleep(backoff)
                    backoff = min(backoff * 2, 30)
                continue
            except Exception as e:
                logger.info(f"Telegram: no network ({e})")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)
                continue
            for u in ups:
                offset = u["update_id"] + 1
                try:
                    self._on_update(u)
                except Exception as e:
                    logger.exception(f"Telegram handler error: {e}")

    def _on_update(self, u):
        msg = u.get("message")
        if not msg or "text" not in msg:
            return
        cid = str(msg["chat"]["id"])
        if cid != self.chat_id:
            who = (msg.get("from") or {}).get("username") or (msg.get("from") or {}).get("first_name") or "?"
            if time.time() - self._seen_strangers.get(cid, 0) > 300:
                logger.warning(f"Telegram: IGNORED a message from another chat (id {cid}, user {who}). "
                               f"Your own chat id is the one in TELEGRAM_CHAT_ID.")
                self._seen_strangers[cid] = time.time()
            return
        text = msg["text"].strip()
        reply = self._reply_for()
        age = time.time() - msg.get("date", time.time())
        if age > self.max_age and not re.match(r"^/?(stop|halt)\b", text.lower()):
            logger.info(f"Telegram: ignored an old message ({int(age)} s old): {text[:40]}")
            reply.text(f"⏱ Ignored an old command ({int(age)} s old). Send it again if you still want it.")
            return
        logger.info(f"Telegram command: {text[:80]}")
        if self._handler:
            self._handler(text, reply)

    # ------------------------------------------------------------------ end
    def stop(self):
        self._running = False
