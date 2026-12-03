"""Priority 1 adapter: Yonex Korea Official Mall (yonexmall.com).

Polite serial fetching (CP949 encoding, 3-5s delay between requests), plus direct
product-page restock checks (`var runout = false/true`) for previously seen items.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from ..models import RawItem
from ..util import http_get, iso, normalize_url, parse_price, polite_sleep, strip_html
from .base import SourceAdapter

_LI_RE = re.compile(r'<li[^>]*style=["\']width:25%["\'][^>]*>(.*?)</li>', re.S | re.I)
_GOODSNO_RE = re.compile(r"goodsno=(\d+)")
_NAME_RE = re.compile(r'class=["\']item_name["\'][^>]*>.*?<a[^>]*>(.*?)</a>', re.S | re.I)
_IMG_RE = re.compile(r'<div[^>]*class=["\']item_img["\'][^>]*>.*?<img[^>]+src=[\'"]([^\'"]+)[\'"]', re.S | re.I)
_PRICE_BLK_RE = re.compile(r'<div[^>]*class=["\']item_price["\'][^>]*>(.*?)</div>', re.S | re.I)
_STRIKE_RE = re.compile(r"<strike[^>]*>(.*?)</strike>", re.S | re.I)
_BOLD_RE = re.compile(r"<b[^>]*>(.*?)</b>", re.S | re.I)
_SIZE_RE = re.compile(r'class=["\']filter_size["\'][^>]*>(.*?)</span>', re.S | re.I)
_SOLDOUT_RE = re.compile(r"el-goods-soldout-image|soldout|일시품절|품절", re.I)
_RUNOUT_RE = re.compile(r"var\s+runout\s*=\s*(true|false)\s*;", re.I)
_DETAIL_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)


def parse_search_html(html_text: str, base_url: str, query: str = "") -> list[RawItem]:
    if 'class="list_style01"' in html_text:
        section = html_text.split('class="list_style01"', 1)[1]
        section = section.split("<!-- 페이징", 1)[0]
    else:
        section = html_text

    now_iso = iso()
    items: list[RawItem] = []
    seen_ids: set[str] = set()
    for block in _LI_RE.findall(section):
        gm = _GOODSNO_RE.search(block)
        if not gm:
            continue
        goodsno = gm.group(1)
        if goodsno in seen_ids:
            continue
        seen_ids.add(goodsno)

        nm = _NAME_RE.search(block)
        title = strip_html(nm.group(1)) if nm else ""
        if not title:
            continue

        img_m = _IMG_RE.search(block)
        img_url = normalize_url(img_m.group(1), base_url) if img_m else ""

        price = None
        orig_price = None
        for pblk in _PRICE_BLK_RE.findall(block):
            if "권장소비자가" in pblk:
                continue
            sm = _STRIKE_RE.search(pblk)
            bm = _BOLD_RE.search(pblk)
            if sm:
                orig_price = parse_price(strip_html(sm.group(1)))
            if bm:
                price = parse_price(strip_html(bm.group(1)))
            if price is None:
                price = parse_price(strip_html(pblk))

        soldout = bool(_SOLDOUT_RE.search(block))
        size_m = _SIZE_RE.search(block)
        snippet = strip_html(size_m.group(1)) if size_m else ""

        items.append(RawItem(
            item_id=f"yonexmall:{goodsno}",
            kind="product",
            source="yonex_mall",
            priority=2.0,
            mall="요넥스 코리아 공식몰",
            title=title,
            url=f"{base_url.rstrip('/')}/shop/goods/goods_view.php?goodsno={goodsno}",
            price=price,
            original_price=orig_price,
            image_url=img_url,
            stock_status="SOLD_OUT" if soldout else "IN_STOCK",
            snippet=snippet,
            published_at=now_iso,
            matched_query=query,
        ))
    return items


def parse_detail_stock(html_text: str) -> str:
    """Inspect yonexmall goods_view.php for exact stock status (`var runout`)."""
    m = _RUNOUT_RE.search(html_text)
    if m:
        return "SOLD_OUT" if m.group(1).lower() == "true" else "IN_STOCK"
    if re.search(r"품절된\s*상품|일시\s*품절", html_text):
        return "SOLD_OUT"
    return "UNKNOWN"


class YonexMallAdapter(SourceAdapter):
    name = "yonex_mall"
    priority = 2.0

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        base = self.cfg.get("base_url", "https://www.yonexmall.com").rstrip("/")
        delay = float(self.cfg.get("delay_seconds", 3))
        queries = self.cfg.get("search_queries", ["안세영", "ASY", "한정"])
        by_id: dict[str, RawItem] = {}

        for idx, q in enumerate(queries):
            if idx:
                polite_sleep(delay)
            q_cp949 = quote(q.encode("cp949", errors="ignore"))
            url = f"{base}/shop/goods/goods_search.php?searched=Y&skey=all&sword={q_cp949}&search_sort=regdt"
            res = http_get(url, encoding="cp949")
            if res.not_modified:
                continue
            for it in parse_search_html(res.text, base, query=q):
                existing = by_id.get(it.item_id)
                if existing:
                    if q not in existing.matched_query:
                        existing.matched_query = f"{existing.matched_query}, {q}".strip(", ")
                else:
                    by_id[it.item_id] = it

        # Direct product-page check for previously tracked SOLD_OUT / URGENT items not found in search
        max_checks = int(self.cfg.get("max_detail_checks", 10))
        if seen_items and max_checks > 0:
            watch_ids = [
                k for k, v in seen_items.items()
                if k.startswith("yonexmall:")
                and k not in by_id
                and (v.get("grade") == "URGENT_LIMITED" or v.get("stock_status") == "SOLD_OUT")
            ][:max_checks]
            for item_id in watch_ids:
                polite_sleep(delay)
                prev = seen_items[item_id]
                res = http_get(prev["url"], encoding="cp949")
                if res.not_modified:
                    continue
                stock = parse_detail_stock(res.text)
                if stock == "UNKNOWN":
                    continue
                by_id[item_id] = RawItem(
                    item_id=item_id,
                    kind="product",
                    source="yonex_mall",
                    priority=2.0,
                    mall="요넥스 코리아 공식몰",
                    title=prev["title"],
                    url=prev["url"],
                    price=prev.get("price"),
                    original_price=prev.get("original_price"),
                    image_url=prev.get("image_url", ""),
                    stock_status=stock,
                    snippet="개별 상품 페이지 직접 재고 확인",
                    published_at=iso(),
                    matched_query=prev.get("matched_query", "직접감시"),
                )

        return list(by_id.values())
