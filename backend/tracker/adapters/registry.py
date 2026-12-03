"""Adapter registry: runs enabled adapters in priority order with strict failure/block isolation."""
from __future__ import annotations

from .. import config
from ..models import RawItem
from ..util import BlockedError
from .badminton_mania import BadmintonManiaAdapter
from .base import SourceAdapter
from .google_news import GoogleNewsAdapter
from .instagram_apify import InstagramApifyAdapter
from .naver_blog import NaverBlogAdapter
from .naver_shopping import NaverShoppingAdapter
from .yonex_mall import YonexMallAdapter

ADAPTERS: list[type[SourceAdapter]] = [
    InstagramApifyAdapter,  # Priority 1 (Yonex official Instagram)
    YonexMallAdapter,       # Priority 2 (Yonex Korea official mall)
    BadmintonManiaAdapter,  # Priority 3 (BadmintonMania shop)
    NaverBlogAdapter,       # Priority 3 (Naver Blog Badminton Mania)
    GoogleNewsAdapter,      # Priority 3 (Google News RSS)
    NaverShoppingAdapter,   # Priority 4 (Naver Shopping API backup)
]


def build_adapters() -> list[SourceAdapter]:
    cfg = config.load("sources")
    instances = [cls(cfg.get(cls.name, {})) for cls in ADAPTERS]
    instances.sort(key=lambda a: a.priority)
    return instances


def run_all(seen_items: dict | None = None) -> tuple[list[RawItem], list[dict]]:
    items: list[RawItem] = []
    statuses: list[dict] = []
    for adapter in build_adapters():
        st = {
            "name": adapter.name,
            "label": adapter.label,
            "priority": adapter.priority,
            "enabled": adapter.is_enabled(),
            "status": "ok",
            "items": 0,
            "message": "",
        }
        if not st["enabled"]:
            st["status"] = "skipped"
            st["message"] = adapter.disabled_reason()
            print(f"[skip] P{adapter.priority:g} {adapter.name}: {st['message']}")
        else:
            try:
                got = adapter.fetch(seen_items=seen_items)
                items.extend(got)
                st["items"] = len(got)
                note = getattr(adapter, "status_note", "")
                if note:
                    st["message"] = note
                if getattr(adapter, "used_sample", False):
                    st["status"] = "sample"
                tag = "sample" if st["status"] == "sample" else "ok"
                print(f"[{tag:6s}] P{adapter.priority:g} {adapter.name}: {len(got)} items" + (f" ({note})" if note else ""))
            except BlockedError as e:
                st["status"] = "blocked"
                st["message"] = str(e)[:260]
                print(f"[block] P{adapter.priority:g} {adapter.name}: {e}")
            except Exception as e:  # noqa: BLE001 - isolate every adapter
                st["status"] = "error"
                st["message"] = str(e)[:260]
                print(f"[fail] P{adapter.priority:g} {adapter.name}: {e}")
        statuses.append(st)
    return items, statuses
