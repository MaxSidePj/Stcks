"""Small HTTP helpers (standard library only) shared by all radar sources."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def get(url: str, headers: dict | None = None, timeout: int = 40, attempts: int = 3) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, **(headers or {})})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < attempts - 1:
                time.sleep(2 + attempt * 4)
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < attempts - 1:
                time.sleep(3)
                continue
            raise
    raise RuntimeError("unreachable")


def get_json(url: str, headers: dict | None = None, timeout: int = 40) -> dict:
    return json.loads(get(url, headers, timeout))


def sec_headers() -> dict:
    email = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    if "@" not in email:
        sys.exit("Set SEC_CONTACT_EMAIL (SEC requires a contact email in the User-Agent).")
    return {"User-Agent": f"CatalystRadar/1.0 {email}", "Accept-Encoding": "identity"}


def sec_get(url: str, timeout: int = 60) -> bytes:
    data = get(url, sec_headers(), timeout)
    time.sleep(0.12)  # SEC fair-access: max 10 requests per second
    return data


def html_text(raw: bytes | str) -> str:
    """Visible text of an HTML/XBRL document, whitespace-collapsed."""
    s = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    s = re.sub(r"(?is)<(script|style|ix:header)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()
