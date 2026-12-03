"""Priority 2 adapter: Naver Blog search (Badminton Mania & community restock/release tips).

- When NAVER_CLIENT_ID & NAVER_CLIENT_SECRET are set: uses the official free Naver Blog Search API.
- Otherwise: falls back to zero-auth Google RSS queries scoped to `site:blog.naver.com`.
"""
from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from urllib.parse import quote, quote_plus

from ..models import RawItem
from ..util import BlockedError, http_get, iso, make_hash, parse_date, polite_sleep, strip_html, utcnow
from .base import SourceAdapter

API_URL = "https://openapi.naver.com/v1/search/blog.json?query={q}&display={display}&sort=date"
RSS_URL = "https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"


def parse_api_json(payload: dict, query: str) -> list[RawItem]:
    items: list[RawItem] = []
    for row in payload.get("items", []):
        title = strip_html(row.get("title") or "")
        link = (row.get("link") or "").strip()
        desc = strip_html(row.get("description") or "")
        blogger = strip_html(row.get("bloggername") or "네이버 블로그")
        dt = parse_date(row.get("postdate")) or utcnow()
        if not title or not link:
            continue
        items.append(RawItem(
            item_id=f"nblog:{make_hash(link)}",
            kind="blog",
            source="naver_blog",
            priority=3.0,
            mall=f"네이버 블로그 ({blogger})",
            title=title,
            url=link,
            stock_status="UNKNOWN",
            snippet=desc[:260],
            published_at=iso(dt),
            matched_query=query,
        ))
    return items


def parse_rss_fallback(xml_text: str, query: str) -> list[RawItem]:
    root = ET.fromstring(xml_text)
    items: list[RawItem] = []
    for node in root.iter("item"):
        title = strip_html(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        desc = strip_html(node.findtext("description") or "")
        dt = parse_date(node.findtext("pubDate")) or utcnow()
        if not title or not link:
            continue
        items.append(RawItem(
            item_id=f"nblog:{make_hash(title)}",
            kind="blog",
            source="naver_blog",
            priority=3.0,
            mall="네이버 블로그 (배드민턴 매니아 검색)",
            title=title,
            url=link,
            stock_status="UNKNOWN",
            snippet=desc[:260],
            published_at=iso(dt),
            matched_query=query,
        ))
    return items


class NaverBlogAdapter(SourceAdapter):
    name = "naver_blog"
    priority = 3.0

    def _creds(self) -> tuple[str, str]:
        return os.environ.get("NAVER_CLIENT_ID", "").strip(), os.environ.get("NAVER_CLIENT_SECRET", "").strip()

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        cid, secret = self._creds()
        delay = float(self.cfg.get("delay_seconds", 3))
        by_id: dict[str, RawItem] = {}
        errors: list[str] = []
        if cid and secret:
            headers = {"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret}
            display = int(self.cfg.get("display", 20))
            for idx, q in enumerate(self.cfg.get("api_queries", [])):
                if idx:
                    polite_sleep(delay)
                try:
                    res = http_get(API_URL.format(q=quote(q), display=display), headers=headers, check_block=False)
                    for it in parse_api_json(json.loads(res.text), query=q):
                        by_id.setdefault(it.item_id, it)
                except BlockedError:
                    raise
                except Exception as e:  # noqa: BLE001
                    errors.append(str(e))
            if not by_id and errors:
                raise RuntimeError("; ".join(errors))
            return list(by_id.values())

        # Zero-auth fallback via Google RSS
        for idx, q in enumerate(self.cfg.get("rss_fallback_queries", [])):
            if idx:
                polite_sleep(delay)
            try:
                res = http_get(RSS_URL.format(q=quote_plus(q)), check_block=False)
                for it in parse_rss_fallback(res.text, query=q):
                    by_id.setdefault(it.item_id, it)
            except BlockedError:
                raise
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
        if not by_id and errors:
            raise RuntimeError("; ".join(errors))
        return list(by_id.values())
