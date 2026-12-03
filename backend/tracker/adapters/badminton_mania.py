"""Priority 2 adapter: BadmintonMania Official Shop (badmintonmania.co.kr, Cafe24)."""
from __future__ import annotations

import re
from urllib.parse import quote

from ..models import RawItem
from ..util import http_get, iso, normalize_url, parse_price, polite_sleep, strip_html
from .base import SourceAdapter

_LI_RE = re.compile(r'<li[^>]+id=["\']anchorBoxId_(\d+)["\'][^>]*>(.*?)</li>', re.S | re.I)
_LINK_RE = re.compile(r'<div[^>]*class=["\']name["\'][^>]*>.*?<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.S | re.I)
_IMG_RE = re.compile(r'<div[^>]*class=["\']thumbnail["\'][^>]*>.*?<img[^>]+src=["\']([^"\']+)["\']', re.S | re.I)
_DATA_PRICE_RE = re.compile(r'ec-data-price=["\']([^"\']+)["\']', re.I)
_DATA_CUSTOM_RE = re.compile(r'ec-data-custom=["\']([^"\']+)["\']', re.I)
_PRICE_DIV_RE = re.compile(r'<div[^>]*class=["\']price["\'][^>]*>(.*?)</div>', re.S | re.I)
_ICON_DIV_RE = re.compile(r'<div[^>]*class=["\']icon["\'][^>]*>(.*?)</div>', re.S | re.I)
_SOLDOUT_RE = re.compile(r"soldout|품절|일시품절|icon_soldout", re.I)


def parse_search_html(html_text: str, base_url: str, query: str = "") -> list[RawItem]:
    now_iso = iso()
    items: list[RawItem] = []
    seen: set[str] = set()
    for pid, block in _LI_RE.findall(html_text):
        if pid in seen:
            continue
        seen.add(pid)

        lm = _LINK_RE.search(block)
        if not lm:
            continue
        url = normalize_url(lm.group(1), base_url)
        raw_title = strip_html(lm.group(2))
        # Strip Cafe24 hidden label "상품명 :"
        title = re.sub(r"^상품명\s*:\s*", "", raw_title).strip()
        if not title:
            continue

        im = _IMG_RE.search(block)
        img_url = normalize_url(im.group(1), base_url) if im else ""

        pm = _DATA_PRICE_RE.search(block)
        cm = _DATA_CUSTOM_RE.search(block)
        price = parse_price(pm.group(1)) if pm else None
        if price is None:
            pdiv = _PRICE_DIV_RE.search(block)
            price = parse_price(strip_html(pdiv.group(1))) if pdiv else None
        orig_price = parse_price(cm.group(1)) if cm else None

        icon_m = _ICON_DIV_RE.search(block)
        icon_html = icon_m.group(1) if icon_m else ""
        soldout = bool(_SOLDOUT_RE.search(icon_html))

        items.append(RawItem(
            item_id=f"mania:{pid}",
            kind="product",
            source="badminton_mania",
            priority=3.0,
            mall="배드민턴매니아 공식몰",
            title=title,
            url=url,
            price=price,
            original_price=orig_price,
            image_url=img_url,
            stock_status="SOLD_OUT" if soldout else "IN_STOCK",
            snippet="배드민턴매니아 검색 결과",
            published_at=now_iso,
            matched_query=query,
        ))
    return items


class BadmintonManiaAdapter(SourceAdapter):
    name = "badminton_mania"
    priority = 3.0

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        base = self.cfg.get("base_url", "https://www.badmintonmania.co.kr").rstrip("/")
        delay = float(self.cfg.get("delay_seconds", 3))
        by_id: dict[str, RawItem] = {}
        for idx, q in enumerate(self.cfg.get("search_queries", ["안세영", "요넥스 한정"])):
            if idx:
                polite_sleep(delay)
            url = f"{base}/product/search.html?keyword={quote(q)}"
            res = http_get(url, encoding="utf-8")
            if res.not_modified:
                continue
            for it in parse_search_html(res.text, base, query=q):
                by_id.setdefault(it.item_id, it)
        return list(by_id.values())
