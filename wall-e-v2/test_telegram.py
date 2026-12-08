"""
Telegram set-up helper.   python3 test_telegram.py

  1. Checks the bot token (TELEGRAM_BOT_TOKEN in config.py, or env var WALLE_TELEGRAM_TOKEN).
  2. If TELEGRAM_CHAT_ID is not set yet: open your bot in Telegram, press START / send any message,
     run this again - it prints your chat id.
  3. If both are set: sends the same "WALL-E is ONLINE" message the robot sends at power-on (WiFi name, password, IP).
Stop wall_e_main.py first (two programs must not read the same bot at once).
"""
import sys
import time

import requests

import config as cfg
from remote import netinfo
from remote.telegram_bot import PLACEHOLDERS, TelegramBridge, TelegramError

token = str(cfg.TELEGRAM_BOT_TOKEN).strip()
chat = str(cfg.TELEGRAM_CHAT_ID).strip()
if token in PLACEHOLDERS:
    sys.exit("TELEGRAM_BOT_TOKEN is not set. In Telegram talk to @BotFather -> /newbot -> copy the token into config.py")
bot = TelegramBridge(token, chat or "0")
try:
    me = bot.get_me()
except (TelegramError, ConnectionError) as e:
    sys.exit(f"Token check FAILED: {e}")
print(f"Bot OK: @{me['username']}")

if chat in PLACEHOLDERS:
    print("No chat id yet. Open https://t.me/%s in Telegram, press START, send 'hi' - waiting 60 s ..." % me["username"])
    end = time.time() + 60
    while time.time() < end:
        try:
            ups = bot._call("getUpdates", {"timeout": 5}, timeout=15)
        except Exception as e:
            sys.exit(f"getUpdates failed: {e}")
        for u in ups:
            m = u.get("message")
            if m:
                print(f"\nYour chat id is:  {m['chat']['id']}   (from {m['from'].get('first_name', '?')})")
                print("Put it in config.py:  TELEGRAM_CHAT_ID = \"%s\"" % m["chat"]["id"])
                sys.exit(0)
    sys.exit("Nothing received. Press START in your bot and run again.")

info = netinfo.get_info()
print(netinfo.format_info(info, html=False, show_password=cfg.SEND_WIFI_PASSWORD))
text = "🤖 <b>WALL-E test message</b>\n" + netinfo.format_info(info, html=True, show_password=cfg.SEND_WIFI_PASSWORD)
try:
    bot._call("sendMessage", {"chat_id": chat, "text": text, "parse_mode": "HTML"})
    print("\nMessage sent - check Telegram.")
except Exception as e:
    print(f"\nSending FAILED: {e}\n(If it says 'chat not found': open the bot in Telegram and press START first.)")
