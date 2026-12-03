import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tracker.adapters.badminton_mania import parse_search_html as parse_mania
from tracker.adapters.instagram_apify import InstagramApifyAdapter, build_apify_payload, build_direct_urls
from tracker.adapters.registry import build_adapters
from tracker.adapters.yonex_mall import parse_detail_stock, parse_search_html as parse_yonex
from tracker.filtering.classifier import EXCLUDED, GENERAL_NEW, URGENT_LIMITED, evaluate
from tracker.models import RawItem
from tracker.notifier.telegram import format_alert
from tracker.pipeline import should_skip_recent
from tracker.state import store
from tracker.util import iso

NOW = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)

YONEX_SAMPLE_HTML = """
<div class="list_style01"><ul class="clearfix">
  <li style="width:25%">
    <div class="item_img">
      <a href="../goods/goods_view.php?goodsno=9001"><img src="https://www.yonexmall.com/shop/data/goods/a.png" class="" /></a>
      <span class="filter_size">사이즈 : 4U</span>
    </div>
    <div class="item_name"><a href="../goods/goods_view.php?goodsno=9001">안세영 ASY 리미티드 아스트록스 77 프로 한정판</a></div>
    <div class="item_price info">권장소비자가</div>
    <div class="item_price"><strike>310,000</strike><b>289,000</b></div>
  </li>
  <li style="width:25%">
    <div class="item_img">
      <a href="../goods/goods_view.php?goodsno=9002"><img src="https://www.yonexmall.com/shop/data/goods/b.png" class="el-goods-soldout-image" /></a>
    </div>
    <div class="item_name"><a href="../goods/goods_view.php?goodsno=9002">ASTROX 77 TOUR (ONLINE EXCLUSIVE)</a></div>
    <div class="item_price"><b>169,000</b></div>
  </li>
</ul></div><!-- 페이징 -->
"""

MANIA_SAMPLE_HTML = """
<ul><li id="anchorBoxId_943" class="custom">
  <div class="thumbnail"><a href="/product/test/943/"><img src="//www.badmintonmania.co.kr/img.jpg" /></a></div>
  <div class="description" ec-data-custom="310,000" ec-data-price="259,000">
    <div class="name"><a href="/product/test/943/"><span>상품명</span> : <span>요넥스 아스트록스77 PRO 선수용 배드민턴라켓 안세영</span></a></div>
    <div class="icon"></div>
  </div>
</li></ul>
"""


def make_item(**kwargs) -> RawItem:
    base = dict(
        item_id="yonexmall:9001",
        kind="product",
        source="yonex_mall",
        priority=2.0,
        mall="요넥스 코리아 공식몰",
        title="요넥스 안세영 ASY 리미티드 아스트록스 77 프로",
        url="https://www.yonexmall.com/shop/goods/goods_view.php?goodsno=9001",
        price=289000,
        stock_status="IN_STOCK",
        published_at=iso(NOW - timedelta(days=2)),
        matched_query="안세영",
    )
    base.update(kwargs)
    return RawItem(**base)


class TestParsersAndPriority(unittest.TestCase):
    def test_adapter_priority_order(self):
        adapters = build_adapters()
        self.assertEqual(adapters[0].name, "instagram")
        self.assertEqual(adapters[0].priority, 1.0)
        self.assertEqual(adapters[1].name, "yonex_mall")
        self.assertEqual(adapters[1].priority, 2.0)

    def test_yonex_parser(self):
        items = parse_yonex(YONEX_SAMPLE_HTML, "https://www.yonexmall.com", "안세영")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].priority, 2.0)
        self.assertEqual(items[0].price, 289000)
        self.assertEqual(items[0].stock_status, "IN_STOCK")
        self.assertEqual(items[1].stock_status, "SOLD_OUT")

    def test_yonex_detail_stock(self):
        self.assertEqual(parse_detail_stock("var runout = false;"), "IN_STOCK")
        self.assertEqual(parse_detail_stock("var runout = true;"), "SOLD_OUT")

    def test_mania_parser(self):
        items = parse_mania(MANIA_SAMPLE_HTML, "https://www.badmintonmania.co.kr", "안세영")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].priority, 3.0)
        self.assertEqual(items[0].price, 259000)

    def test_apify_payload_caps_limit_and_disables_comments(self):
        cfg = {"accounts": ["yonex_kr", "@yonex_badminton"], "hashtags": ["#안세영"], "results_limit": 50, "only_posts_newer_than_days": 30}
        urls = build_direct_urls(cfg)
        self.assertIn("https://www.instagram.com/yonex_kr/", urls)
        self.assertIn("https://www.instagram.com/yonex_badminton/", urls)
        self.assertTrue(any("/explore/tags/" in u for u in urls))
        payload = build_apify_payload(cfg)
        self.assertEqual(payload["resultsLimit"], 10)        # strictly capped at 10
        self.assertEqual(payload["resultsType"], "posts")    # comments disabled
        self.assertEqual(payload["onlyPostsNewerThan"], "30 days")

    def test_apify_sample_fallback_and_exception_safety(self):
        adapter = InstagramApifyAdapter({"targets_config": "instagram_targets"})
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("APIFY_API_TOKEN", None)
            items = adapter.fetch()
            self.assertTrue(adapter.used_sample)
            self.assertEqual(len(items), 3)
            evals = [evaluate(it) for it in items]
            urgent = [e for e in evals if e.grade == URGENT_LIMITED]
            excluded = [e for e in evals if e.grade == EXCLUDED]
            self.assertEqual(len(urgent), 1)   # sample_asy77 passes
            self.assertEqual(len(excluded), 2) # tennis + 45d old post filtered out

        # With token set, network timeout/error must NOT crash pipeline
        with patch.dict(os.environ, {"APIFY_API_TOKEN": "dummy_test_token"}):
            with patch("tracker.adapters.instagram_apify.http_post_json", side_effect=TimeoutError("60s timeout")):
                got = adapter.fetch()
                self.assertEqual(got, [])
                self.assertFalse(adapter.used_sample)
                self.assertIn("실패", adapter.status_note)


class TestStrictPlayerEditionFilter(unittest.TestCase):
    def test_urgent_player_edition_p1_instagram(self):
        ig = make_item(
            item_id="ig:abc", kind="social", source="instagram", priority=1.0,
            mall="요넥스 공식 인스타 (@yonex_kr)", price=None, stock_status="UNKNOWN",
            title="[안세영 ASY 에디션] ASTROX 77 PRO 한정판 출시 안내",
        )
        ev = evaluate(ig, now=NOW)
        self.assertEqual(ev.grade, URGENT_LIMITED)
        self.assertEqual(ev.score, 100)  # 30 + 55 + 15 + 10 clamped to 100

    def test_p2_and_p3_have_equal_weight(self):
        p2 = evaluate(make_item(source="yonex_mall", priority=2.0, title="안세영 아스트록스 77 한정판"), now=NOW)
        p3 = evaluate(make_item(source="badminton_mania", priority=3.0, mall="배드민턴매니아 공식몰",
                                title="안세영 아스트록스 77 한정판"), now=NOW)
        self.assertEqual(p2.score, p3.score)
        self.assertEqual(p2.score, 75)  # 20 (source) + 45 (limited) + 10 (<=7d)
        self.assertEqual(p2.grade, URGENT_LIMITED)

    def test_non_player_limited_is_excluded(self):
        # Generic limited without player name must NOT pass
        ev = evaluate(make_item(title="ASTROX 77 TOUR (ONLINE EXCLUSIVE)", price=169000), now=NOW)
        self.assertEqual(ev.grade, EXCLUDED)
        self.assertIn("선수/에디션명", ev.exclude_reason)

    def test_missing_series_or_77_is_excluded(self):
        ev_no_series = evaluate(make_item(title="안세영 ASY 에어러스 X 한정판 77"), now=NOW)
        self.assertEqual(ev_no_series.grade, EXCLUDED)
        self.assertIn("아스트록스 시리즈", ev_no_series.exclude_reason)

        ev_no_77 = evaluate(make_item(title="안세영 ASY 아스트록스 88 한정판 177000원"), now=NOW)
        self.assertEqual(ev_no_77.grade, EXCLUDED)
        self.assertIn("모델번호 77", ev_no_77.exclude_reason)

    def test_all_three_groups_without_limited_keyword_is_general(self):
        ev = evaluate(make_item(
            source="badminton_mania", priority=3.0, mall="배드민턴매니아 공식몰",
            title="요넥스 아스트록스77 PRO 선수용 배드민턴라켓 안세영", price=259000,
        ), now=NOW)
        self.assertEqual(ev.grade, GENERAL_NEW)
        self.assertEqual(ev.score, 45)  # 20 (P3) + 15 (PRO) + 10 (<=7d)

    def test_30_day_recency_cutoff(self):
        old = evaluate(make_item(published_at=iso(NOW - timedelta(days=31))), now=NOW)
        self.assertEqual(old.grade, EXCLUDED)
        self.assertIn("30일", old.exclude_reason)

        mid = evaluate(make_item(published_at=iso(NOW - timedelta(days=20)), title="안세영 아스트록스 77 한정판"), now=NOW)
        self.assertEqual(mid.grade, URGENT_LIMITED)
        self.assertEqual(mid.score, 70)  # 20 + 45 + 5 (8..30d)

    def test_blacklist_and_open_market_excluded(self):
        ev1 = evaluate(make_item(title="안세영 ASY 아스트록스 77 단체복 한정판", price=35000), now=NOW)
        self.assertEqual(ev1.grade, EXCLUDED)
        ev2 = evaluate(make_item(mall="쿠팡 로켓배송"), now=NOW)
        self.assertEqual(ev2.grade, EXCLUDED)


class TestStateAndAlerts(unittest.TestCase):
    def test_new_dedupe_restock_and_30d_prune(self):
        state = {"updated_at": "", "items": {}}
        urgent = evaluate(make_item(stock_status="IN_STOCK"), now=NOW)

        state, alerts = store.reconcile(state, [urgent], {"yonex_mall"}, now=NOW)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].event_type, "NEW")

        # Duplicate suppressed
        state, alerts2 = store.reconcile(state, [urgent], {"yonex_mall"}, now=NOW + timedelta(hours=1))
        self.assertEqual(len(alerts2), 0)

        # SOLD_OUT -> RESTOCK after 7h cooldown
        sold = evaluate(make_item(stock_status="SOLD_OUT"), now=NOW + timedelta(hours=2))
        state, _ = store.reconcile(state, [sold], {"yonex_mall"}, now=NOW + timedelta(hours=2))
        restocked = evaluate(make_item(stock_status="IN_STOCK"), now=NOW + timedelta(hours=9))
        state, alerts3 = store.reconcile(state, [restocked], {"yonex_mall"}, now=NOW + timedelta(hours=9))
        self.assertEqual(len(alerts3), 1)
        self.assertEqual(alerts3[0].event_type, "RESTOCK")

        text, markup = format_alert(alerts3[0])
        self.assertIn("재입고 포착!", text)
        self.assertIn("inline_keyboard", markup)

        # Pruned once older than 30 days
        state, _ = store.reconcile(state, [], set(), now=NOW + timedelta(days=35))
        self.assertEqual(len(state["items"]), 0)

    def test_save_and_load_state(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "seen_items.json"
            store.save_state(p, {"items": {"a": {"title": "t"}}}, NOW)
            loaded = store.load_state(p)
            self.assertEqual(loaded["items"]["a"]["title"], "t")

    def test_min_interval_guard_for_backup_cron(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "latest.json"
            out.write_text('{"generated_at": "2026-12-03T01:30:00Z"}', encoding="utf-8")
            skip, _ = should_skip_recent(out, 5.0, NOW)  # 30 mins elapsed -> skip backup slot
            self.assertTrue(skip)
            skip2, _ = should_skip_recent(out, 5.0, NOW + timedelta(hours=5))  # 5.5h elapsed -> run!
            self.assertFalse(skip2)


if __name__ == "__main__":
    unittest.main()
