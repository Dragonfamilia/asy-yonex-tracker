"""End-to-end monitor pipeline: collect -> filter/classify -> reconcile state -> notify -> export."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .adapters import registry
from .filtering.classifier import EXCLUDED, GENERAL_NEW, URGENT_LIMITED, evaluate
from .models import RawItem
from .notifier.telegram import TelegramNotifier
from .state import store
from .util import iso, parse_date, utcnow

STATE_PATH = config.DATA_DIR / "seen_items.json"
OUTPUT_PATH = config.SITE_DATA_DIR / "latest.json"


def _sort_key(rec: dict) -> tuple:
    grade_rank = 0 if rec.get("grade") == URGENT_LIMITED else 1
    stock_rank = 0 if rec.get("stock_status") == "IN_STOCK" else (1 if rec.get("stock_status") == "UNKNOWN" else 2)
    return (grade_rank, stock_rank, float(rec.get("priority", 9)), -int(rec.get("score", 0)), rec.get("last_seen", ""))


def should_skip_recent(output_path: Path, min_interval_hours: float, now: datetime) -> tuple[bool, str]:
    """Return (skip, reason) if latest.json was already refreshed within min_interval_hours."""
    if min_interval_hours <= 0 or not output_path.exists():
        return False, ""
    try:
        prev = json.loads(output_path.read_text(encoding="utf-8"))
        prev_dt = parse_date(prev.get("generated_at"))
    except (OSError, ValueError):
        return False, ""
    if not prev_dt:
        return False, ""
    elapsed = now - prev_dt
    if elapsed < timedelta(hours=min_interval_hours):
        mins = int(elapsed.total_seconds() // 60)
        return True, f"최근 {mins}분 전 이미 갱신됨 (최소 간격 {min_interval_hours:g}시간 — 중복 호출 및 Apify 크레딧 절약)"
    return False, ""


def run(
    *,
    fetch: bool = True,
    dry_run: bool = False,
    no_notify: bool = False,
    min_interval_hours: float = 0.0,
    now: datetime | None = None,
    extra_items: list[RawItem] | None = None,
    state_path: Path = STATE_PATH,
    output_path: Path = OUTPUT_PATH,
) -> dict:
    now = now or utcnow()
    if fetch and min_interval_hours > 0:
        skip, reason = should_skip_recent(output_path, min_interval_hours, now)
        if skip:
            print(f"[skip] {reason}")
            return {"skipped": True, "reason": reason}
    rules = config.load("rules")
    state = store.load_state(state_path)
    # Remove test sample items automatically once a real APIFY_API_TOKEN is configured
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        state["items"] = {k: v for k, v in state.get("items", {}).items() if not k.startswith("ig:sample_")}
    is_initial_seed = len(state.get("items", {})) == 0

    raw_items: list[RawItem] = list(extra_items or [])
    statuses: list[dict] = []
    if fetch:
        fetched, statuses = registry.run_all(seen_items=state.get("items", {}))
        raw_items.extend(fetched)
    elif output_path.exists():
        try:
            statuses = json.loads(output_path.read_text(encoding="utf-8")).get("sources", [])
        except (OSError, ValueError):
            statuses = []

    ok_sources = {s["name"] for s in statuses if s["status"] == "ok"}

    evaluated = [evaluate(it, rules, now=now) for it in raw_items]
    excluded_count = sum(1 for e in evaluated if e.grade == EXCLUDED)
    kept_count = len(evaluated) - excluded_count

    notify_general = os.environ.get("NOTIFY_GENERAL", "").strip().lower() in ("1", "true", "yes")
    state, alerts = store.reconcile(
        state, evaluated, ok_sources, now=now, notify_general=notify_general, rules=rules
    )

    notifier = TelegramNotifier(dry_run=dry_run or no_notify)
    # On initial baseline seed run (empty seen_items.json), send at most top 3 urgent alerts to avoid flooding
    alerts_to_send = alerts[:3] if is_initial_seed else alerts
    sent_count = 0 if no_notify else notifier.send_alerts(alerts_to_send)

    # Alert user if Priority 1 (Yonex Mall) was blocked
    for s in statuses:
        if s["name"] == "yonex_mall" and s["status"] == "blocked" and not no_notify:
            notifier.send_block_warning(s["label"], s["message"])

    if not dry_run:
        store.save_state(state_path, state, now)

    all_records = sorted(state["items"].values(), key=_sort_key)
    products = [r for r in all_records if r.get("kind") == "product"]
    feeds = sorted(
        [r for r in all_records if r.get("kind") != "product"],
        key=lambda r: (0 if r.get("grade") == URGENT_LIMITED else 1, r.get("published_at", "")),
        reverse=False,
    )
    # Sort feeds newest-first within grade
    feeds.sort(key=lambda r: (0 if r.get("grade") == URGENT_LIMITED else 1, -int(r.get("score", 0))))

    summary = {
        "total_products": len(products),
        "urgent_limited": sum(1 for p in products if p.get("grade") == URGENT_LIMITED),
        "in_stock": sum(1 for p in products if p.get("stock_status") == "IN_STOCK"),
        "in_stock_urgent": sum(
            1 for p in products if p.get("grade") == URGENT_LIMITED and p.get("stock_status") == "IN_STOCK"
        ),
        "general_new": sum(1 for p in products if p.get("grade") == GENERAL_NEW),
        "feeds_count": len(feeds),
        "raw_collected": len(raw_items),
        "noise_filtered": excluded_count,
        "alerts_triggered": len(alerts),
        "alerts_sent": sent_count,
    }

    payload = {
        "generated_at": iso(now),
        "schedule_note": "6시간마다 자동 감시 (GitHub Actions)",
        "telegram_configured": notifier.is_configured,
        "summary": summary,
        "sources": statuses,
        "recent_alerts": [
            {
                "event_type": a.event_type,
                "event_ko": a.event_ko,
                "item_id": a.item.raw.item_id,
                "title": a.item.raw.title,
                "mall": a.item.raw.mall,
                "price": a.item.raw.price,
                "url": a.item.raw.url,
                "grade_ko": a.item.grade_ko,
                "score": a.item.score,
                "at": iso(now),
            }
            for a in alerts
        ],
        "products": products,
        "feeds": feeds[:30],
    }

    if not dry_run:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    print(
        f"[done] raw={len(raw_items)} kept={kept_count} filtered_noise={excluded_count} "
        f"products={len(products)} feeds={len(feeds)} alerts={len(alerts)} (sent={sent_count})"
    )
    return payload
