"""Priority 1 adapter: Official Apify `apify/instagram-scraper` REST API (no external SDK).

Key guarantees:
  - Uses standard-library HTTP POST directly to `run-sync-get-dataset-items` (never crawls Instagram directly).
  - Reads secret token strictly from env var `APIFY_API_TOKEN` (never hardcoded).
  - When `APIFY_API_TOKEN` is unset locally, returns sample Apify JSON from `config/instagram_sample.json`
    so the full pipeline can be verified end-to-end without error.
  - Strictly caps `resultsLimit` to <= 10 and keeps `resultsType="posts"` (no comments) to protect $5 free credits.
  - Enforces <= 60s timeout and catches all network/API exceptions so the pipeline never crashes.
  - Monitored accounts & hashtags are loaded from a dedicated config file (`config/instagram_targets.json`).
"""
from __future__ import annotations

import json
import os
from datetime import timedelta
from urllib.parse import quote

from .. import config
from ..models import RawItem
from ..util import http_post_json, iso, make_hash, parse_date, utcnow
from .base import SourceAdapter

ACTOR_ID = "apify~instagram-scraper"
RUN_SYNC_URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items?timeout={timeout}"
MAX_RESULTS_LIMIT = 10
MAX_TIMEOUT_SECONDS = 60


def build_direct_urls(targets_cfg: dict) -> list[str]:
    urls: list[str] = []
    for account in targets_cfg.get("accounts", []):
        handle = str(account).strip().lstrip("@").strip("/")
        if handle:
            urls.append(f"https://www.instagram.com/{quote(handle)}/")
    for tag in targets_cfg.get("hashtags", []):
        clean = str(tag).strip().lstrip("#").strip("/")
        if clean:
            urls.append(f"https://www.instagram.com/explore/tags/{quote(clean)}/")
    return urls


def build_apify_payload(targets_cfg: dict) -> dict:
    """Build cost-capped input payload for apify/instagram-scraper (posts only, max 10, no comments)."""
    raw_limit = int(targets_cfg.get("results_limit", MAX_RESULTS_LIMIT))
    capped_limit = max(1, min(raw_limit, MAX_RESULTS_LIMIT))
    days = max(1, int(targets_cfg.get("only_posts_newer_than_days", 30)))
    return {
        "directUrls": build_direct_urls(targets_cfg),
        "resultsType": "posts",          # posts only — comments scraping disabled
        "resultsLimit": capped_limit,    # strictly capped at <= 10 to save $5/mo free credits
        "onlyPostsNewerThan": f"{days} days",
        "addParentData": False,
        "enhanceUserSearchWithFacebookPage": False,
    }


def load_sample_rows() -> list[dict]:
    path = config.CONFIG_DIR / "instagram_sample.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        rows = json.load(f)
    now = utcnow()
    out: list[dict] = []
    for r in rows:
        row = dict(r)
        if not row.get("timestamp") and "ageDays" in row:
            row["timestamp"] = iso(now - timedelta(days=float(row["ageDays"])))
        out.append(row)
    return out


def map_posts(rows: list[dict], *, is_sample: bool = False) -> list[RawItem]:
    items: list[RawItem] = []
    for r in rows:
        caption = (r.get("caption") or "").strip()
        if not caption:
            continue
        owner = (r.get("ownerUsername") or "").strip().lstrip("@")
        short_code = str(r.get("shortCode") or r.get("id") or make_hash(caption[:80]))
        prefix = "ig:sample_" if is_sample and not short_code.startswith("sample_") else "ig:"
        url = r.get("url") or f"https://www.instagram.com/p/{short_code}/"
        published = parse_date(r.get("timestamp")) or utcnow()
        first_line = caption.splitlines()[0][:160]
        label_prefix = "[샘플] " if is_sample else ""
        items.append(RawItem(
            item_id=f"{prefix}{short_code}",
            kind="social",
            source="instagram",
            priority=1.0,
            mall=f"{label_prefix}요넥스 공식 인스타 (@{owner})" if owner else f"{label_prefix}요넥스 공식 인스타",
            title=first_line,
            url=url,
            image_url=(r.get("displayUrl") or "").strip(),
            stock_status="UNKNOWN",
            snippet=caption[:320],
            published_at=iso(published),
            matched_query=f"@{owner}" if owner else "instagram",
            raw_extra={"sample": is_sample},
        ))
    return items


class InstagramApifyAdapter(SourceAdapter):
    name = "instagram"
    priority = 1.0

    def __init__(self, cfg: dict) -> None:
        super().__init__(cfg)
        self.status_note = ""
        self.used_sample = False

    def _token(self) -> str:
        return os.environ.get("APIFY_API_TOKEN", "").strip()

    def _targets_cfg(self) -> dict:
        name = self.cfg.get("targets_config", "instagram_targets")
        return config.load(name)

    def is_enabled(self) -> bool:
        return True

    def fetch(self, seen_items: dict | None = None) -> list[RawItem]:
        token = self._token()
        targets_cfg = self._targets_cfg()
        payload = build_apify_payload(targets_cfg)

        if not token:
            self.used_sample = True
            self.status_note = "샘플 모드 (APIFY_API_TOKEN 미설정 — 테스트 JSON으로 전체 파이프라인 검증)"
            rows = load_sample_rows()[: payload["resultsLimit"]]
            return map_posts(rows, is_sample=True)

        self.used_sample = False
        if not payload["directUrls"]:
            self.status_note = "감시 대상(instagram_targets.json)이 비어 있습니다."
            return []

        timeout = max(5, min(int(targets_cfg.get("timeout_seconds", MAX_TIMEOUT_SECONDS)), MAX_TIMEOUT_SECONDS))
        actor = self.cfg.get("actor", ACTOR_ID)
        endpoint = RUN_SYNC_URL.format(actor=actor, timeout=timeout)
        headers = {"Authorization": f"Bearer {token}"}

        try:
            rows = http_post_json(endpoint, payload, timeout=timeout, headers=headers)
            if not isinstance(rows, list):
                self.status_note = "Apify 응답이 JSON 배열 형식이 아닙니다."
                return []
            capped = rows[: payload["resultsLimit"]]
            self.status_note = f"Apify REST API 정상 수집 (최대 {payload['resultsLimit']}건 제한 · 댓글 제외)"
            return map_posts(capped, is_sample=False)
        except Exception as e:  # noqa: BLE001 - never crash pipeline on Apify timeout/error
            self.status_note = f"Apify API 요청 실패(다음 소스로 안전 진행): {str(e)[:180]}"
            print(f"[warn] instagram apify error (continuing pipeline): {e}")
            return []
