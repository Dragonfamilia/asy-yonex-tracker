"""Core data models for products, news/blog posts, and alert events."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class RawItem:
    item_id: str                  # stable key, e.g. "yonexmall:7897", "mania:943"
    kind: str                     # product | news | blog | social
    source: str                   # adapter name
    priority: float               # 1, 1.5, 2, 3
    mall: str                     # display mall / source name
    title: str
    url: str
    price: int | None = None      # KRW
    original_price: int | None = None
    image_url: str = ""
    stock_status: str = "UNKNOWN" # IN_STOCK | SOLD_OUT | UNKNOWN
    snippet: str = ""
    published_at: str = ""        # ISO 8601 UTC
    matched_query: str = ""
    raw_extra: dict = field(default_factory=dict)

    def text(self) -> str:
        return f"{self.title} {self.snippet} {self.matched_query}".strip()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EvaluatedItem:
    raw: RawItem
    grade: str                    # URGENT_LIMITED | GENERAL_NEW | EXCLUDED
    grade_ko: str                 # 긴급: 한정판 출시/재입고 | 일반 신상 | 제외
    score: int
    category: str                 # racket | shoes | bag | apparel | news | other
    reasons: list[str] = field(default_factory=list)
    exclude_reason: str = ""


@dataclass
class AlertEvent:
    event_type: str               # NEW | RESTOCK
    event_ko: str                 # 신규 출시 | 재입고 포착!
    item: EvaluatedItem
    prev_stock: str = "NONE"
