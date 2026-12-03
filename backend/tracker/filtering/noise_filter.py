"""Strict Player Edition noise filter: blacklist, open-market, min price, 30-day window, 3-group AND."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .. import config
from ..models import RawItem
from ..util import parse_date, utcnow

_NON_BADMINTON_RE = re.compile(
    r"\b(ezone|vcore|percept|pro\s*staff|babolat|saferun|carbon\s*cruise)\b|테니스|러닝화",
    re.IGNORECASE,
)


def detect_category(item: RawItem, rules: dict) -> str:
    if item.kind in ("news", "blog", "social"):
        return item.kind
    text = item.title.lower()
    for cat, kws in rules.get("category_keywords", {}).items():
        if any(k.lower() in text for k in kws):
            return cat
    return "other"


def _has_player_or_edition(text: str, keywords: list[str]) -> bool:
    for kw in keywords:
        kl = kw.lower()
        if kl.isascii() and len(kl) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(kl)}(?![a-z0-9])", text):
                return True
        elif kl in text:
            return True
    return False


def _has_model_number(text: str, number: str) -> bool:
    return bool(re.search(rf"(?<!\d){re.escape(str(number))}(?!\d)", text))


def check_noise(
    item: RawItem,
    rules: dict | None = None,
    *,
    now: datetime | None = None,
) -> tuple[bool, str, str]:
    """Return (passed, category, exclude_reason)."""
    rules = rules or config.load("rules")
    now = now or utcnow()
    title_l = item.title.lower()
    # Evaluate actual content (title + snippet), never matched_query, to guarantee real matches.
    content_l = f"{item.title} {item.snippet}".lower()
    mall_l = item.mall.lower()
    category = detect_category(item, rules)

    # 1. Non-badminton (Yonex tennis rackets EZONE/VCORE or running shoes)
    if _NON_BADMINTON_RE.search(title_l):
        return False, category, "비배드민턴(테니스/러닝) 상품 제외"

    # 2. Hard blacklist keywords
    for kw in rules.get("blacklist_keywords", []):
        if kw.lower() in title_l:
            return False, category, f"블랙리스트 키워드({kw})"

    # 3. Blocked open-market sellers (Coupang / 11st / Ali / etc.)
    if item.kind == "product":
        for bad_mall in rules.get("blocked_malls", []):
            if bad_mall.lower() in mall_l:
                return False, category, f"오픈마켓 판매처 제외({item.mall})"

    # 4. Category minimum price floor
    if item.kind == "product" and item.price is not None:
        floors = rules.get("min_price_krw", {})
        min_p = int(floors.get(category, floors.get("default", 25000)))
        if item.price < min_p:
            return False, category, f"최소 가격 미달({item.price:,}원 < {min_p:,}원)"

    # 5. 30-day recency window (today minus window_days .. today)
    window_days = int(rules.get("window_days", 30))
    pub_dt = parse_date(item.published_at)
    if pub_dt and (now - pub_dt) > timedelta(days=window_days):
        return False, category, f"최근 {window_days}일 기간 초과"

    # 6. Strict 3-group AND gate for Player Edition target (An Se-young ASY Astrox 77)
    tg = rules.get("target_groups", {})
    has_g1 = _has_player_or_edition(content_l, tg.get("player_or_edition", ["안세영", "asy", "an se young"]))
    has_g2 = any(k.lower() in content_l for k in tg.get("series", ["아스트록스", "astrox"]))
    has_g3 = _has_model_number(content_l, tg.get("model_number", "77"))

    missing: list[str] = []
    if not has_g1:
        missing.append("선수/에디션명")
    if not has_g2:
        missing.append("아스트록스 시리즈")
    if not has_g3:
        missing.append("모델번호 77")
    if missing:
        return False, category, f"필수 3그룹 미충족({', '.join(missing)} 누락)"

    return True, category, ""
