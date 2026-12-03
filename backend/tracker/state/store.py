"""State memory (data/seen_items.json) to prevent duplicate alerts and catch restocks.

Alerts fire ONLY when:
  1. A qualifying item is newly discovered (`NEW`) with stock != SOLD_OUT, OR
  2. A previously SOLD_OUT item flips back to IN_STOCK (`RESTOCK`) outside the cooldown window.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .. import config
from ..filtering.classifier import EXCLUDED, GENERAL_NEW, URGENT_LIMITED
from ..models import AlertEvent, EvaluatedItem
from ..util import iso, parse_date, utcnow


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"updated_at": "", "items": {}}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("items", {})
    return data


def save_state(path: Path, state: dict, now: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = iso(now)
    with path.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _in_cooldown(last_alerted_at: str | None, now: datetime, hours: float) -> bool:
    if not last_alerted_at or hours <= 0:
        return False
    dt = parse_date(last_alerted_at)
    if not dt:
        return False
    return (now - dt) < timedelta(hours=hours)


def reconcile(
    state: dict,
    evaluated: list[EvaluatedItem],
    ok_sources: set[str],
    *,
    now: datetime | None = None,
    notify_general: bool = False,
    rules: dict | None = None,
) -> tuple[dict, list[AlertEvent]]:
    """Update seen_items state in-place and return (updated_state, alert_events)."""
    now = now or utcnow()
    now_iso = iso(now)
    rules = rules or config.load("rules")
    st_cfg = rules.get("state", {})
    miss_threshold = int(st_cfg.get("miss_threshold", 2))
    cooldown_h = float(st_cfg.get("restock_cooldown_hours", 6))
    max_days = int(st_cfg.get("max_history_days", 90))

    items_map: dict[str, dict] = dict(state.get("items", {}))
    seen_this_run: set[str] = set()
    alerts: list[AlertEvent] = []

    for ev in evaluated:
        if ev.grade == EXCLUDED:
            continue
        r = ev.raw
        seen_this_run.add(r.item_id)
        prev = items_map.get(r.item_id)
        qualifies_alert = ev.grade == URGENT_LIMITED or (notify_general and ev.grade == GENERAL_NEW)

        event: AlertEvent | None = None
        if prev is None:
            # Brand new item: notify if available (or social/news/blog announcement)
            if qualifies_alert and r.stock_status != "SOLD_OUT":
                event = AlertEvent(event_type="NEW", event_ko="신규 출시", item=ev, prev_stock="NONE")
            record = {
                "item_id": r.item_id,
                "kind": r.kind,
                "source": r.source,
                "priority": r.priority,
                "mall": r.mall,
                "title": r.title,
                "url": r.url,
                "price": r.price,
                "original_price": r.original_price,
                "image_url": r.image_url,
                "category": ev.category,
                "grade": ev.grade,
                "grade_ko": ev.grade_ko,
                "score": ev.score,
                "reasons": ev.reasons,
                "stock_status": r.stock_status,
                "snippet": r.snippet,
                "matched_query": r.matched_query,
                "first_seen": now_iso,
                "last_seen": now_iso,
                "published_at": r.published_at or now_iso,
                "last_alerted_at": now_iso if event else "",
                "last_alert_event": event.event_type if event else "",
                "miss_count": 0,
                "restock_count": 0,
            }
            items_map[r.item_id] = record
        else:
            prev_stock = prev.get("stock_status", "UNKNOWN")
            # Restock transition: SOLD_OUT -> IN_STOCK
            if (
                prev_stock == "SOLD_OUT"
                and r.stock_status == "IN_STOCK"
                and qualifies_alert
                and not _in_cooldown(prev.get("last_alerted_at"), now, cooldown_h)
            ):
                event = AlertEvent(event_type="RESTOCK", event_ko="재입고 포착!", item=ev, prev_stock=prev_stock)
                prev["last_alerted_at"] = now_iso
                prev["last_alert_event"] = "RESTOCK"
                prev["restock_count"] = int(prev.get("restock_count", 0)) + 1

            prev.update({
                "title": r.title,
                "url": r.url,
                "mall": r.mall,
                "priority": r.priority,
                "price": r.price if r.price is not None else prev.get("price"),
                "original_price": r.original_price if r.original_price is not None else prev.get("original_price"),
                "image_url": r.image_url or prev.get("image_url", ""),
                "category": ev.category,
                "grade": ev.grade,
                "grade_ko": ev.grade_ko,
                "score": ev.score,
                "reasons": ev.reasons,
                "stock_status": r.stock_status if r.stock_status != "UNKNOWN" else prev_stock,
                "snippet": r.snippet or prev.get("snippet", ""),
                "last_seen": now_iso,
                "miss_count": 0,
            })
            items_map[r.item_id] = prev

        if event:
            alerts.append(event)

    # Enforce 30-day recency window on stored history (no items older than max_history_days).
    cutoff = now - timedelta(days=max_days)
    pruned: dict[str, dict] = {}
    for item_id, rec in items_map.items():
        if item_id not in seen_this_run and rec.get("source") in ok_sources and rec.get("kind") == "product":
            misses = int(rec.get("miss_count", 0)) + 1
            rec["miss_count"] = misses
            if misses >= miss_threshold and rec.get("stock_status") == "IN_STOCK":
                rec["stock_status"] = "SOLD_OUT"

        ref_dt = parse_date(rec.get("published_at")) or parse_date(rec.get("last_seen")) or now
        if ref_dt >= cutoff:
            pruned[item_id] = rec

    state["items"] = pruned
    return state, alerts
