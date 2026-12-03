"""Player Edition scorer (0-100) and classifier: [긴급: 한정판 출시/재입고] vs [일반 신상] vs [제외].

Weights (Priority 2 & Priority 3 share identical weight):
  - Source priority: P1 Instagram (+30), P2 Yonex Mall (+20), P3 Shops/Blog/News (+20), P4 Backup (+10)
  - Limited/Player Edition keywords: +45 (+10 bonus when 2+ distinct keywords match)
  - Model precision (ASY / PRO): +15
  - Recency: <=7d (+10), 8..30d (+5)
  - Penalty (outlet/kids/old season): -35
Urgent grade requires BOTH score >= 70 AND at least one limited/edition keyword.
"""
from __future__ import annotations

import re
from datetime import datetime

from .. import config
from ..models import EvaluatedItem, RawItem
from ..util import parse_date, utcnow
from .noise_filter import check_noise

URGENT_LIMITED = "URGENT_LIMITED"
GENERAL_NEW = "GENERAL_NEW"
EXCLUDED = "EXCLUDED"

GRADE_KO = {
    URGENT_LIMITED: "긴급: 한정판 출시/재입고",
    GENERAL_NEW: "일반 신상",
    EXCLUDED: "제외",
}


def _match_keywords(text: str, keywords: list[str]) -> list[str]:
    found: list[str] = []
    for k in keywords:
        kl = k.lower()
        if kl.isascii() and len(kl) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(kl)}(?![a-z0-9])", text):
                found.append(k)
        elif kl in text:
            found.append(k)
    return found


def evaluate(
    item: RawItem,
    rules: dict | None = None,
    *,
    now: datetime | None = None,
) -> EvaluatedItem:
    rules = rules or config.load("rules")
    now = now or utcnow()
    passed, category, exclude_reason = check_noise(item, rules, now=now)
    if not passed:
        return EvaluatedItem(
            raw=item, grade=EXCLUDED, grade_ko=GRADE_KO[EXCLUDED],
            score=0, category=category, exclude_reason=exclude_reason,
        )

    sc = rules.get("scoring", {})
    title_l = item.title.lower()
    content_l = f"{item.title} {item.snippet}".lower()

    score = 0
    reasons: list[str] = ["3그룹 일치(안세영/ASY·아스트록스·77)"]

    # 1. Source priority weight (P1=+30, P2=+20, P3=+20, P4=+10)
    prio_key = str(int(item.priority))
    prio_pts = int(sc.get("priority_weights", {"1": 30, "2": 20, "3": 20, "4": 10}).get(prio_key, 10))
    score += prio_pts
    reasons.append(f"{prio_key}순위 출처 +{prio_pts}")

    # 2. Limited / Player Edition keywords (deduplicate substring overlaps like '한정' inside '한정판')
    raw_lim = _match_keywords(content_l, sc.get("limited_keywords", []))
    lim_hits = [k for k in raw_lim if not any(k != other and k.lower() in other.lower() for other in raw_lim)]
    if lim_hits:
        pts = int(sc.get("limited_points", 45))
        if len(set(lim_hits)) >= 2:
            pts += int(sc.get("limited_multi_bonus", 10))
        score += pts
        reasons.append(f"한정판 키워드({', '.join(lim_hits[:3])}) +{pts}")

    # 3. Model precision (ASY / PRO)
    prec_hits = _match_keywords(content_l, sc.get("precision_keywords", ["asy", "pro", "프로"]))
    if prec_hits:
        pts = int(sc.get("precision_points", 15))
        score += pts
        reasons.append(f"모델 정밀({prec_hits[0]}) +{pts}")

    # 4. Recency within 30-day window
    pub_dt = parse_date(item.published_at) or now
    age_days = max(0.0, (now - pub_dt).total_seconds() / 86400)
    if age_days <= 7:
        pts = int(sc.get("recency_7d_points", 10))
        score += pts
        reasons.append(f"최근 7일 +{pts}")
    else:
        pts = int(sc.get("recency_30d_points", 5))
        score += pts
        reasons.append(f"최근 30일 +{pts}")

    # 5. Penalty keywords
    pen_hits = _match_keywords(title_l, sc.get("penalty_keywords", []))
    if pen_hits:
        pts = int(sc.get("penalty_points", 35))
        score -= pts
        reasons.append(f"감점({pen_hits[0]}) -{pts}")

    score = max(0, min(100, score))

    urgent_th = int(sc.get("urgent_threshold", 70))
    general_th = int(sc.get("general_threshold", 40))

    # Strict Player Edition limited check: requires both high score AND limited keyword
    if score >= urgent_th and lim_hits:
        grade = URGENT_LIMITED
    elif score >= general_th:
        grade = GENERAL_NEW
    else:
        grade = EXCLUDED

    return EvaluatedItem(
        raw=item,
        grade=grade,
        grade_ko=GRADE_KO[grade],
        score=score,
        category=category,
        reasons=reasons,
        exclude_reason="" if grade != EXCLUDED else f"점수 미달({score}점)",
    )
