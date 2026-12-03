"""Abstract source adapter contract."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import RawItem


class SourceAdapter(ABC):
    name: str = "base"
    priority: float = 9.0

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg or {}
        self.priority = float(self.cfg.get("priority", self.priority))
        self.label = self.cfg.get("label", self.name)

    def is_enabled(self) -> bool:
        return True

    def disabled_reason(self) -> str:
        return ""

    @abstractmethod
    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        ...
