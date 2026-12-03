"""Polite HTTP utilities (ETag/304, encoding handling, block detection) and text helpers."""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

USER_AGENT = "asy-yonex-tracker/1.0 (+https://github.com/; respectful public product monitor)"

_BLOCK_PATTERNS = re.compile(
    r"cf-browser-verification|cloudflare|recaptcha|hcaptcha|turnstile|access denied|보안\s*문자|자동\s*입력\s*방지|접근이\s*차단",
    re.IGNORECASE,
)


class BlockedError(RuntimeError):
    """Raised when a remote site returns 403/429 or a WAF/CAPTCHA challenge. Never bypassed."""


@dataclass
class HttpResult:
    status: int
    text: str
    url: str
    etag: str = ""
    last_modified: str = ""
    not_modified: bool = False


def http_get(
    url: str,
    *,
    encoding: str = "utf-8",
    timeout: int = 15,
    headers: dict | None = None,
    etag: str = "",
    last_modified: str = "",
    check_block: bool = True,
) -> HttpResult:
    """Polite single GET with optional ETag/If-Modified-Since and immediate block detection."""
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.5",
    }
    if etag:
        hdrs["If-None-Match"] = etag
    if last_modified:
        hdrs["If-Modified-Since"] = last_modified
    if headers:
        hdrs.update(headers)

    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ct = (resp.headers.get("Content-Type") or "").lower()
            enc = "cp949" if ("euc-kr" in ct or "cp949" in ct or encoding == "cp949") else "utf-8"
            try:
                text = raw.decode(enc)
            except UnicodeDecodeError:
                text = raw.decode("cp949" if enc == "utf-8" else "utf-8", errors="replace")
            if check_block and len(text) < 25000 and _BLOCK_PATTERNS.search(text):
                raise BlockedError(f"보안 챌린지(WAF/CAPTCHA) 감지 — 직접 확인 필요: {url}")
            return HttpResult(
                status=resp.status,
                text=text,
                url=resp.geturl(),
                etag=resp.headers.get("ETag", ""),
                last_modified=resp.headers.get("Last-Modified", ""),
            )
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return HttpResult(status=304, text="", url=url, etag=etag, last_modified=last_modified, not_modified=True)
        if e.code in (403, 429):
            raise BlockedError(f"HTTP {e.code} 접근 제한 감지 — 우회 없이 중단: {url}") from e
        raise RuntimeError(f"HTTP {e.code}: {url}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"연결 실패 ({e}): {url}") from e


def http_post_json(url: str, payload: dict, *, timeout: int = 60, headers: dict | None = None):
    hdrs = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", text or ""))).strip()


def parse_price(text: str | int | None) -> int | None:
    if isinstance(text, int):
        return text if text > 0 else None
    if not text:
        return None
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{4,7})", str(text))
    if not m:
        return None
    val = int(m.group(1).replace(",", ""))
    return val if 100 <= val <= 10_000_000 else None


def normalize_url(url: str, base: str = "") -> str:
    u = html.unescape((url or "").strip())
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return base.rstrip("/") + u
    if u.startswith("../") and base:
        return base.rstrip("/") + "/shop/" + u[3:]
    return u


def make_hash(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:14]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    try:
        dt = parsedate_to_datetime(v)
    except (TypeError, ValueError):
        try:
            if len(v) == 8 and v.isdigit():  # YYYYMMDD from Naver Blog API
                dt = datetime.strptime(v, "%Y%m%d").replace(tzinfo=timezone.utc)
            else:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def polite_sleep(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)


def load_dotenv(path) -> None:
    """Load simple KEY=VALUE lines from .env if present (never overrides existing env vars)."""
    import os
    from pathlib import Path

    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v
