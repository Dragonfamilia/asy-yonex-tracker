"""Priority 3 backup adapter: Naver Shopping Search Open API (free, 25k/day).

Automatically enabled when NAVER_CLIENT_ID and NAVER_CLIENT_SECRET are set.
"""
from __future__ import annotations

import json
import os
from urllib.parse import quote

from ..models import RawItem
from ..util import http_get, iso, make_hash, parse_price, strip_html
from .base import SourceAdapter

API_URL = "https://openapi.naver.com/v1/search/shop.json?query={q}&display={display}&sort=date"


def parse_shop_json(payload: dict, query: str) -> list[RawItem]:
    now_iso = iso()
    items: list[RawItem] = []
    for row in payload.get("items", []):
        title = strip_html(row.get("title") or "")
        link = (row.get("link") or "").strip()
        mall = strip_html(row.get("mallName") or "네이버 쇼핑")
        pid = str(row.get("productId") or make_hash(link))
        price = parse_price(row.get("lprice"))
        if not title or not link:
            continue
        items.append(RawItem(
            item_id=f"nshop:{pid}",
            kind="product",
            source="naver_shopping",
            priority=4.0,
            mall=mall,
            title=title,
            url=link,
            price=price,
            image_url=(row.get("image") or "").strip(),
            stock_status="IN_STOCK",
            snippet=f"브랜드: {row.get('brand') or ''} · {row.get('category3') or ''}".strip(" ·"),
            published_at=now_iso,
            matched_query=query,
        ))
    return items


class NaverShoppingAdapter(SourceAdapter):
    name = "naver_shopping"
    priority = 4.0

    def _creds(self) -> tuple[str, str]:
        return os.environ.get("NAVER_CLIENT_ID", "").strip(), os.environ.get("NAVER_CLIENT_SECRET", "").strip()

    def is_enabled(self) -> bool:
        cid, secret = self._creds()
        return bool(cid and secret)

    def disabled_reason(self) -> str:
        return "NAVER_CLIENT_ID/SECRET 미설정 (Secrets에 키 추가 시 쇼핑·블로그 API 자동 활성)"

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        cid, secret = self._creds()
        headers = {"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret}
        display = int(self.cfg.get("display", 30))
        by_id: dict[str, RawItem] = {}
        for q in self.cfg.get("queries", []):
            res = http_get(API_URL.format(q=quote(q), display=display), headers=headers, check_block=False)
            for it in parse_shop_json(json.loads(res.text), query=q):
                by_id.setdefault(it.item_id, it)
        return list(by_id.values())
