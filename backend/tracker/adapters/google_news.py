"""Priority 2 adapter: Google News RSS (zero-auth release & limited-edition announcements)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from urllib.parse import quote_plus

from ..models import RawItem
from ..util import BlockedError, http_get, iso, make_hash, parse_date, polite_sleep, strip_html, utcnow
from .base import SourceAdapter

BASE_URL = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={ceid}"


def parse_feed(xml_text: str, query: str = "") -> list[RawItem]:
    root = ET.fromstring(xml_text)
    items: list[RawItem] = []
    for node in root.iter("item"):
        title = strip_html(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        src = node.find("source")
        outlet = strip_html(src.text) if (src is not None and src.text) else "Google 뉴스"
        suffix = f" - {outlet}"
        if outlet and title.endswith(suffix):
            title = title[: -len(suffix)].strip()
        desc = strip_html(node.findtext("description") or "")
        dt = parse_date(node.findtext("pubDate")) or utcnow()
        if not title or not link:
            continue
        items.append(RawItem(
            item_id=f"gnews:{make_hash(title)}",
            kind="news",
            source="google_news",
            priority=3.0,
            mall=outlet,
            title=title,
            url=link,
            stock_status="UNKNOWN",
            snippet=desc[:240] if desc != title else "",
            published_at=iso(dt),
            matched_query=query,
        ))
    return items


class GoogleNewsAdapter(SourceAdapter):
    name = "google_news"
    priority = 3.0

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        delay = float(self.cfg.get("delay_seconds", 4))
        by_id: dict[str, RawItem] = {}
        errors: list[str] = []
        # Initial pause so back-to-back Google RSS queries after naver_blog do not trigger HTTP 429
        polite_sleep(delay)
        for idx, entry in enumerate(self.cfg.get("queries", [])):
            if idx:
                polite_sleep(delay)
            q = entry["q"]
            url = BASE_URL.format(
                q=quote_plus(q),
                hl=entry.get("hl", "ko"),
                gl=entry.get("gl", "KR"),
                ceid=quote_plus(entry.get("ceid", "KR:ko")),
            )
            try:
                res = http_get(url, check_block=False)
                for it in parse_feed(res.text, query=q):
                    by_id.setdefault(it.item_id, it)
            except BlockedError:
                raise
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
        if not by_id and errors:
            raise RuntimeError("; ".join(errors))
        return list(by_id.values())
