"""Free Telegram Bot API notifier with one-tap buy link inline button.

Env / GitHub Secrets:
  TELEGRAM_BOT_TOKEN
  TELEGRAM_CHAT_ID

If credentials are missing (or dry_run=True), formats and logs messages without failing.
"""
from __future__ import annotations

import os

from ..models import AlertEvent
from ..util import http_post_json

API_URL = "https://api.telegram.org/bot{token}/sendMessage"


def _fmt_price(price: int | None) -> str:
    return f"{price:,}원" if price else "가격 확인 필요"


def format_alert(event: AlertEvent) -> tuple[str, dict]:
    ev = event.item
    r = ev.raw
    badge = "🔥" if event.event_type == "RESTOCK" else "🚨"
    stock_line = "품절 → 구매 가능 (재입고)" if event.event_type == "RESTOCK" else (
        "구매 가능" if r.stock_status == "IN_STOCK" else "새 소식 포착"
    )
    reasons = ", ".join(ev.reasons[:4]) if ev.reasons else "한정판 기준 충족"
    lines = [
        f"{badge} <b>[{ev.grade_ko} · {event.event_ko}]</b>",
        f"<b>{r.title}</b>",
        "",
        f"• 출처/판매처: {r.mall}",
        f"• 가격: {_fmt_price(r.price)}" if r.kind == "product" else f"• 분류: {r.kind}",
        f"• 상태: {stock_line}",
        f"• 한정판 점수: {ev.score}점 ({reasons})",
    ]
    text = "\n".join(lines)
    btn_label = "🛒 구매 페이지 바로가기" if r.kind == "product" else "🔗 게시물/기사 바로가기"
    reply_markup = {"inline_keyboard": [[{"text": btn_label, "url": r.url}]]}
    return text, reply_markup


class TelegramNotifier:
    def __init__(self, dry_run: bool = False) -> None:
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.dry_run = dry_run

    @property
    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send_raw(self, text: str, reply_markup: dict | None = None) -> bool:
        if self.dry_run or not self.is_configured:
            mode = "dry-run" if self.dry_run else "토큰 미설정"
            print(f"[telegram:{mode}]\n{text}\n")
            return False
        payload: dict = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        http_post_json(API_URL.format(token=self.token), payload, timeout=20)
        return True

    def send_alerts(self, events: list[AlertEvent]) -> int:
        sent = 0
        for ev in events:
            text, markup = format_alert(ev)
            if ev.item.raw.raw_extra.get("sample"):
                print(f"[telegram:샘플 검증]\n{text}\n")
                continue
            try:
                if self.send_raw(text, markup):
                    sent += 1
            except Exception as e:  # noqa: BLE001 - never crash pipeline on single alert error
                print(f"[warn] telegram send failed for {ev.item.raw.item_id}: {e}")
        return sent

    def send_block_warning(self, source_label: str, message: str) -> None:
        text = (
            f"⚠️ <b>[감시 안내] {source_label} 접근 제한 감지</b>\n"
            f"{message}\n"
            "차단 우회 없이 안전하게 중단했으며, 배드민턴 전문몰·블로그·뉴스 소스는 정상 감시 중입니다."
        )
        try:
            self.send_raw(text)
        except Exception as e:  # noqa: BLE001
            print(f"[warn] telegram block warning failed: {e}")
