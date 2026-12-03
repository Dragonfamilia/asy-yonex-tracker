"""Entry point for the An Se-young Yonex limited-edition monitor.

Usage:
  python backend/scripts/run_monitor.py [--dry-run] [--no-notify] [--no-fetch]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import config, pipeline  # noqa: E402
from tracker.util import load_dotenv  # noqa: E402


def main() -> None:
    load_dotenv(config.PROJECT_DIR / ".env")
    load_dotenv(config.PROJECT_DIR.parent / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="do not save state or send real Telegram messages")
    ap.add_argument("--no-notify", action="store_true", help="skip Telegram notifications")
    ap.add_argument("--no-fetch", action="store_true", help="export from stored seen_items without fetching")
    args = ap.parse_args()
    pipeline.run(fetch=not args.no_fetch, dry_run=args.dry_run, no_notify=args.no_notify)


if __name__ == "__main__":
    main()
