"""
Network facts for the "I am online" message: Wi-Fi name, Wi-Fi password and IP address.

Works on Raspberry Pi OS Bookworm (NetworkManager / nmcli) and falls back to older tools.
The password is read from the saved connection. If your user is not allowed to read it, either:
  * set  WIFI_PASSWORD = "..."  in config.py, or
  * allow exactly that one command without a password (see CHANGES.md, section L).
"""
import glob
import logging
import re
import subprocess

import config as cfg

logger = logging.getLogger(__name__)


def _run(cmd, timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip()
    except Exception:
        return 1, ""


def split_terse(line):
    """Split one `nmcli -t` line on UNESCAPED colons and undo the escaping (\\: and \\\\)."""
    parts, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur)
    return parts


def get_ssid():
    if getattr(cfg, "WIFI_SSID", ""):
        return cfg.WIFI_SSID
    rc, out = _run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"])
    if rc == 0:
        for line in out.splitlines():
            p = split_terse(line)
            if len(p) >= 2 and p[0] == "yes" and p[1]:
                return p[1]
    rc, out = _run(["iwgetid", "-r"])
    if rc == 0 and out:
        return out
    rc, out = _run(["iw", "dev"])
    if rc == 0:
        m = re.search(r"ssid\s+(.+)", out)
        if m:
            return m.group(1).strip()
    return ""


def _active_wifi_connection():
    rc, out = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
    if rc == 0:
        for line in out.splitlines():
            p = split_terse(line)
            if len(p) >= 2 and p[1] in ("802-11-wireless", "wifi"):
                return p[0]
    return ""


def _nmcli_field(name, field):
    """Value of one connection field, trying without and then with passwordless sudo. -> (found, value)"""
    for prefix in ([], ["sudo", "-n"]):
        rc, out = _run(prefix + ["nmcli", "-s", "-g", field, "connection", "show", name])
        if rc == 0:
            return True, out.splitlines()[0].strip() if out else ""
    return False, ""


def _wpa_supplicant_password(ssid):
    for path in ["/etc/wpa_supplicant/wpa_supplicant.conf"] + glob.glob("/etc/wpa_supplicant/wpa_supplicant-*.conf"):
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        for block in re.findall(r"network\s*=\s*\{(.*?)\}", text, re.S):
            m = re.search(r'ssid\s*=\s*"(.*?)"', block)
            if m and m.group(1) == ssid:
                p = re.search(r'psk\s*=\s*"(.*?)"', block)
                if p:
                    return p.group(1)
    return None


def get_password(ssid):
    """-> password string, "(open network - no password)" or None when it cannot be read."""
    if getattr(cfg, "WIFI_PASSWORD", ""):
        return cfg.WIFI_PASSWORD
    names = [n for n in (_active_wifi_connection(), ssid) if n]
    for name in dict.fromkeys(names):
        found, psk = _nmcli_field(name, "802-11-wireless-security.psk")
        if found and psk:
            return psk
        found, keymgmt = _nmcli_field(name, "802-11-wireless-security.key-mgmt")
        if found and not keymgmt:
            return "(open network - no password)"
    return _wpa_supplicant_password(ssid) if ssid else None


def get_ips():
    """-> [(interface, ip)], Wi-Fi first."""
    ips = []
    rc, out = _run(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    if rc == 0:
        for line in out.splitlines():
            m = re.match(r"\d+:\s+(\S+)\s+inet\s+([\d.]+)/", line)
            if m:
                ips.append((m.group(1), m.group(2)))
    if not ips:
        rc, out = _run(["hostname", "-I"])
        if rc == 0:
            ips = [("net", ip) for ip in out.split() if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip)]
    ips.sort(key=lambda t: 0 if t[0].startswith("wl") else 1)
    return ips


def get_info():
    ssid = get_ssid()
    password = get_password(ssid) if ssid else None
    return {"ssid": ssid, "password": password, "ips": get_ips()}


def format_info(info, html=False, show_password=True):
    """Text block for Telegram (html=True uses <code> so a tap copies the value) or for the terminal."""
    def esc(s):
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")) if html else s

    def code(s):
        return f"<code>{esc(s)}</code>" if html else s

    lines = []
    if info["ssid"]:
        lines.append(f"📶 Wi-Fi name: {code(info['ssid'])}")
        if show_password:
            pw = info["password"]
            lines.append("🔑 Wi-Fi password: " + (code(pw) if pw and not pw.startswith("(") else
                                              esc(pw or "(could not be read - see CHANGES.md section L)")))
    else:
        lines.append("📶 Wi-Fi: not connected (wired or no network)")
    if info["ips"]:
        for iface, ip in info["ips"]:
            lines.append(f"🌐 IP address ({esc(iface)}): {code(ip)}")
    else:
        lines.append("🌐 IP address: none yet")
    return "\n".join(lines)
