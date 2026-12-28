#!/usr/bin/env python3
"""Offline unit/integration tests for the lightweight AIHOT-style feed pipeline.

Run:
    python3 -m unittest discover -s feed_pipeline/tests -v
or:
    python3 feed_pipeline/tests/test_pipeline.py
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PIPELINE_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = PIPELINE_DIR.parent
sys.path.insert(0, str(PIPELINE_DIR))

import collector  # noqa: E402
import fulltext  # noqa: E402
import scorer  # noqa: E402
import main as pipeline_main  # noqa: E402
from notifier import Notifier  # noqa: E402

SOURCES_PATH = PIPELINE_DIR / "sources.json"
MOCK_NOW = datetime(2026, 12, 28, 6, 0, tzinfo=timezone(timedelta(hours=8)))

REQUIRED_ITEM_FIELDS = [
    "id", "hash", "title", "title_zh", "url", "published_at",
    "source", "summary_zh", "why_it_matters", "category", "item_type",
    "score", "relevant", "tags", "cluster_key", "drop_reason",
    "push_title", "push_body",
    "impact_score", "impact_reason", "overview_zh", "key_points", "caveat_zh",
    "overview_version", "full_text_status", "full_text_source",
]
REQUIRED_LLM_FIELDS = [
    "relevant", "score", "category", "item_type", "title_zh", "summary_zh",
    "why_it_matters", "push_title", "push_body", "tags", "cluster_key", "drop_reason",
    "impact_score", "impact_reason",
]


def run_cli(data_dir: Path, extra: list[str] | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    run_env = os.environ.copy()
    run_env.pop("DEEPSEEK_API_KEY", None)
    run_env["PYTHONPATH"] = str(PIPELINE_DIR)
    if env:
        run_env.update(env)
    cmd = [sys.executable, str(PIPELINE_DIR / "main.py"), "--mock", "--data-dir", str(data_dir), "--no-notify"]
    cmd += extra or []
    return subprocess.run(cmd, capture_output=True, text=True, env=run_env, timeout=90)


class MockPipelineIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="aihot-feed-test-")
        cls.data_dir = Path(cls.tmp.name)
        cls.result = run_cli(cls.data_dir)
        if cls.result.returncode != 0:
            raise AssertionError(f"pipeline failed:\nSTDOUT:\n{cls.result.stdout}\nSTDERR:\n{cls.result.stderr}")
        cls.feed = json.loads((cls.data_dir / "feed.json").read_text(encoding="utf-8"))
        cls.state = json.loads((cls.data_dir / "state.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_00_feed_json_schema_and_lengths(self):
        feed = self.feed
        for key in ("generated_at", "version", "mode", "scoring", "window_days", "overview", "items", "clusters", "stats"):
            self.assertIn(key, feed)
        self.assertEqual(feed["mode"], "mock")
        self.assertEqual(feed["version"], 1)
        self.assertEqual(feed["scoring"], "rule")
        self.assertIsInstance(feed["items"], list)
        self.assertGreaterEqual(len(feed["items"]), 6)
        self.assertEqual(feed["overview"]["total"], len(feed["items"]))
        for key in ("title", "date", "summary", "total", "counts", "top_tags", "headline_ids"):
            self.assertIn(key, feed["overview"])

        for item in feed["items"]:
            for field in REQUIRED_ITEM_FIELDS:
                self.assertIn(field, item, f"missing {field} in {item.get('id')}")
            self.assertIsInstance(item["relevant"], bool)
            self.assertTrue(item["relevant"])
            self.assertGreaterEqual(item["score"], 7.0)
            self.assertLessEqual(item["score"], 10.0)
            self.assertIn(item["category"], {"sleep_anesthesia", "ai_neuro", "both"})
            self.assertIn(item["item_type"], {"paper", "preprint", "tool", "news", "blog", "talk", "community"})
            self.assertLessEqual(len(item["title_zh"]), 28, item["title_zh"])
            self.assertLessEqual(len(item["push_title"]), 16, item["push_title"])
            self.assertLessEqual(len(item["push_body"]), 48, item["push_body"])
            self.assertGreaterEqual(len(item["summary_zh"]), 10)
            self.assertIsInstance(item["tags"], list)
            self.assertTrue(item["cluster_key"])
            self.assertEqual(item["scoring"], "rule")
            self.assertTrue(item["url"].startswith("http"))

        scores = [it["score"] for it in feed["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertIn("睡眠与麻醉", feed["overview"]["summary"])

    def test_01_dedupe_and_window(self):
        stats = self.feed["stats"]
        self.assertGreaterEqual(stats["removed_duplicates"], 1)
        self.assertEqual(stats["fetched_raw"], 18)
        self.assertEqual(stats["after_window"], 17)  # one 10-day-old preprint dropped
        self.assertEqual(stats["deduped"], 16)
        dropped_titles = [e.get("title", "") for e in self.state["seen"].values() if e.get("status") == "dropped"]
        self.assertTrue(any("Sleep hygiene tips" in t for t in dropped_titles))
        self.assertTrue(any("Clinical nursing protocol" in t for t in dropped_titles))
        self.assertTrue(any("AI startup raises" in t for t in dropped_titles))
        self.assertFalse(any("Sleep deprivation impairs" in (e.get("title") or "") for e in self.state["seen"].values()))
        # URL-level duplicate from Hacker News must not appear as a separate feed item.
        orexin_items = [it for it in self.feed["items"] if "Orexin" in it["title"]]
        self.assertEqual(len(orexin_items), 1)
        self.assertGreaterEqual(orexin_items[0].get("cluster_size", 1), 2)

    def test_02_similar_event_is_clustered(self):
        item = next(it for it in self.feed["items"] if "Orexin" in it["title"])
        self.assertEqual(item["cluster_size"], 2)
        self.assertEqual(len(item["sources"]), 2)
        source_names = {s["name"] for s in item["sources"]}
        self.assertIn("bioRxiv Neuroscience", source_names)
        self.assertIn("Neuroscience News", source_names)
        cluster = next(c for c in self.feed["clusters"] if c["cluster_key"] == item["cluster_key"])
        self.assertEqual(cluster["size"], 2)
        self.assertEqual(cluster["source_count"], 2)
        self.assertEqual(cluster["representative_id"], item["id"])
        self.assertEqual(len(self.feed["clusters"]), len(self.feed["items"]))

    def test_03_rerun_is_idempotent(self):
        with tempfile.TemporaryDirectory(prefix="aihot-feed-idem-") as tmp:
            data_dir = Path(tmp)
            first = run_cli(data_dir)
            self.assertEqual(first.returncode, 0, first.stderr)
            feed1 = json.loads((data_dir / "feed.json").read_text(encoding="utf-8"))
            state1 = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))

            second = run_cli(data_dir)
            self.assertEqual(second.returncode, 0, second.stderr)
            feed2 = json.loads((data_dir / "feed.json").read_text(encoding="utf-8"))
            state2 = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))

            self.assertEqual([i["id"] for i in feed1["items"]], [i["id"] for i in feed2["items"]])
            for key in ("generated_at", "version", "mode", "scoring", "window_days", "overview", "items", "clusters"):
                self.assertEqual(feed1[key], feed2[key], key)
            self.assertEqual(len(state1["seen"]), len(state2["seen"]))
            self.assertEqual(feed2["stats"]["new_scored"], 0)
            self.assertEqual(feed2["stats"]["selected_new"], 0)
            self.assertEqual(feed2["stats"]["selected_pool"], feed1["stats"]["selected_pool"])

    def test_04_offline_without_api_key_never_touches_network(self):
        with tempfile.TemporaryDirectory(prefix="aihot-feed-offline-") as tmp:
            with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}), \
                    mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used in mock mode")):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = pipeline_main.main(["--mock", "--data-dir", tmp, "--no-notify", "--no-llm"])
            self.assertEqual(code, 0)
            feed = json.loads((Path(tmp) / "feed.json").read_text(encoding="utf-8"))
            self.assertEqual(feed["scoring"], "rule")
            self.assertTrue(all(it["scoring"] == "rule" for it in feed["items"]))

    def test_05_rule_items_have_placeholder_wording(self):
        for item in self.feed["items"]:
            self.assertIn("离线", item["title_zh"])
            self.assertIn("占位摘要", item["summary_zh"])
            self.assertEqual(item["scorer_model"], "")

    def test_06_sources_config_and_fixtures(self):
        config = collector.load_sources(SOURCES_PATH)
        sources = config["sources"]
        self.assertGreaterEqual(len(sources), 15)
        ids = [s["id"] for s in sources]
        self.assertEqual(len(ids), len(set(ids)))
        kinds = {"rss", "europepmc", "hn_algolia"}
        for s in sources:
            self.assertIn(s["kind"], kinds)
            self.assertTrue(s.get("url"))
            self.assertIn(s.get("tier"), {"T1", "T1.5", "T2"})
            if s.get("fixture"):
                self.assertTrue((PIPELINE_DIR / s["fixture"]).is_file(), s["fixture"])
        required_ids = {
            "biorxiv-neuroscience", "arxiv-qbio-nc", "arxiv-cs-ai",
            "europepmc-sleep", "europepmc-neuroai", "the-transmitter",
            "sciencedaily-neuroscience", "sciencedaily-sleep", "neuroscience-news",
            "mit-news-neuroscience", "allen-institute-bluesky",
            "deeplabcut-releases", "suite2p-releases", "sleap-releases",
            "spikeinterface-releases", "hn-neuroai", "bluesky-neuromatch",
            "reddit-neuroscience", "reddit-bci",
        }
        self.assertTrue(required_ids.issubset(set(ids)))


class ScorerAndNotifierUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = collector.load_sources(SOURCES_PATH)
        cls.settings = cls.config["settings"]
        raw_items, _ = collector.collect(
            cls.config, mode="mock", now=MOCK_NOW, base_dir=PIPELINE_DIR,
            only_sources=["biorxiv-neuroscience"],
        )
        cls.raw_item = raw_items[0]
        cls.analysis = scorer.analyze_item(cls.raw_item)

    def test_llm_result_is_normalized_and_clipped(self):
        raw = {
            "relevant": True,
            "score": 15,
            "impact_score": 9,
            "impact_reason": "理由" * 40,
            "category": "not_a_category",
            "item_type": "not_a_type",
            "title_zh": "这是一个特别特别特别特别特别特别特别特别特别特别长的中文标题",
            "summary_zh": "第一句。第二句。第三句。" * 30,
            "why_it_matters": "推荐理由" * 30,
            "push_title": "推送标题" * 20,
            "push_body": "推送正文" * 30,
            "tags": ["NREM", "钙成像", "REM睡眠", "电生理", "食欲素", "多余标签"],
            "cluster_key": "Orexin REM Sleep!",
            "drop_reason": "",
        }
        out = scorer.normalize_llm_result(raw, self.raw_item, self.analysis, self.settings, MOCK_NOW)
        for field in REQUIRED_LLM_FIELDS:
            self.assertIn(field, out)
        self.assertEqual(out["scoring"], "llm")
        self.assertEqual(out["score"], 10.0)
        self.assertIn(out["category"], {"sleep_anesthesia", "ai_neuro", "both"})
        self.assertIn(out["item_type"], {"paper", "preprint", "tool", "news", "blog", "talk", "community"})
        self.assertLessEqual(len(out["title_zh"]), 28)
        self.assertLessEqual(len(out["push_title"]), 16)
        self.assertLessEqual(len(out["push_body"]), 48)
        self.assertLessEqual(len(out["why_it_matters"]), 60)
        self.assertLessEqual(len(out["tags"]), 5)
        self.assertEqual(out["impact_score"], 9.0)
        self.assertLessEqual(len(out["impact_reason"]), 60)
        self.assertEqual(out["cluster_key"], "orexin-rem-sleep")
        self.assertEqual(out["drop_reason"], "")

    def test_low_impact_caps_overall_score(self):
        raw = {
            "relevant": True, "score": 10, "impact_score": 6,
            "impact_reason": "增量工作", "category": "sleep_anesthesia",
            "item_type": "paper", "title_zh": "测试", "summary_zh": "两句。测试。",
            "why_it_matters": "理由", "push_title": "测试", "push_body": "测试",
            "tags": ["测试"], "cluster_key": "test", "drop_reason": "",
        }
        out = scorer.normalize_llm_result(raw, self.raw_item, self.analysis, self.settings, MOCK_NOW)
        self.assertEqual(out["score"], 8.0)
        self.assertEqual(out["impact_score"], 6.0)

    def test_daily_quota_backfills_to_three(self):
        items = []
        for i, score in enumerate([8.0, 7.5, 6.5, 5.5, 4.5, 3.0]):
            items.append({
                "id": f"i_quota_{i}", "relevant": True, "score": score,
                "impact_score": 5.0, "published_at": "2026-12-28T00:00:00Z",
                "drop_reason": "" if score >= 7.0 else "low_score",
                "title": f"item {i}",
            })
        settings = dict(self.settings)
        settings.update({"min_daily_selected": 3, "max_daily_selected": 12, "backfill_min_score": 4.0})
        selected, dropped, meta = pipeline_main.apply_daily_quota(items, settings)
        self.assertEqual(len(selected), 3)
        self.assertEqual(meta["standard_new"], 2)
        self.assertEqual(meta["backfill_new"], 1)
        self.assertEqual(meta["shortfall"], 0)
        self.assertEqual({it["selection_tier"] for it in selected}, {"standard", "backfill"})
        self.assertTrue(any(it["id"] == "i_quota_2" for it in selected))
        self.assertEqual(len(dropped), 3)

    def test_fulltext_url_derivation_and_html_extraction(self):
        self.assertEqual(fulltext._arxiv_id("https://arxiv.org/abs/2412.12345v1"), "2412.12345")
        pdf = fulltext._biorxiv_pdf_url("https://www.biorxiv.org/content/10.1101/2026.01.01.123456v1?rss=1")
        self.assertTrue(pdf.endswith("/10.1101/2026.01.01.123456v1.full.pdf"))
        body = "This is a sentence about sleep circuits and calcium imaging. " * 15
        html = f"<html><body><nav>menu</nav><article><h1>Title</h1><p>{body}</p><p>{body}</p></article></body></html>"
        text = fulltext.html_to_text(html.encode("utf-8"), max_chars=5000)
        self.assertIn("sleep circuits", text)
        self.assertNotIn("menu", text)

    def test_llm_irrelevant_gets_drop_reason(self):
        raw = {"relevant": False, "score": 9, "category": "sleep_anesthesia",
               "item_type": "news", "title_zh": "测试", "summary_zh": "两句。测试。",
               "why_it_matters": "无", "push_title": "测试", "push_body": "测试",
               "tags": ["测试"], "cluster_key": "test", "drop_reason": ""}
        out = scorer.normalize_llm_result(raw, self.raw_item, self.analysis, self.settings, MOCK_NOW)
        self.assertFalse(out["relevant"])
        self.assertTrue(out["drop_reason"])

    def test_overview_fallback_without_api_key(self):
        item = {
            "id": "i_overview_test",
            "summary_zh": "一句简短摘要。",
            "why_it_matters": "推荐理由。",
            "scoring": "llm",
        }
        items = [item]
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            scorer.enrich_overviews(items, settings=self.settings, now=MOCK_NOW)
        self.assertEqual(item["overview_zh"], "一句简短摘要。")
        self.assertEqual(item["overview_scoring"], "rule")
        self.assertTrue(item["caveat_zh"])
        self.assertTrue(item["key_points"])

    def test_overview_result_is_normalized(self):
        item = {
            "id": "i_overview_test",
            "summary_zh": "一句简短摘要。",
            "why_it_matters": "推荐理由。",
            "scoring": "llm",
        }
        raw = {
            "overview_zh": "很长的深度速览。" * 100,
            "key_points": ["要点一", "要点二", "要点三", "要点四", "要点五", "要点六"],
            "caveat_zh": "这只是一个很长的局限说明。" * 20,
        }
        out = scorer.normalize_overview_result(raw, item, self.settings)
        self.assertEqual(out["overview_scoring"], "llm")
        self.assertLessEqual(len(out["overview_zh"]), 700)
        self.assertLessEqual(len(out["key_points"]), 5)
        self.assertLessEqual(len(out["caveat_zh"]), 100)

    def test_noise_and_no_domain_are_dropped_by_rules(self):
        noise_item = dict(self.raw_item, title="Sleep hygiene tips for better rest", summary="Keep a cool bedroom.", force_include=False)
        out = scorer.rule_score(noise_item, scorer.analyze_item(noise_item), MOCK_NOW, self.settings)
        self.assertFalse(out["relevant"])
        self.assertEqual(out["drop_reason"], "mass_sleep_hygiene")
        other = dict(self.raw_item, title="A general story about attention", summary="Cortical circuits and behavior.", force_include=False)
        out2 = scorer.rule_score(other, scorer.analyze_item(other), MOCK_NOW, self.settings)
        self.assertFalse(out2["relevant"])
        self.assertEqual(out2["drop_reason"], "no_domain_match")

    def test_notifier_dry_run_does_not_mark_pushed(self):
        selected = [it for it in scorer.split_selected(
            scorer.score_items(
                collector.collect(self.config, mode="mock", now=MOCK_NOW, base_dir=PIPELINE_DIR)[0],
                settings=self.settings, now=MOCK_NOW, force_rule=True,
            ), self.settings,
        )[0]]
        state = {"seen": {}, "pushed": {}}
        n = Notifier(self.settings, env={})
        result = n.notify(selected, state, MOCK_NOW)
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["channels"], [])
        self.assertEqual(result["sent"], 0)
        self.assertGreaterEqual(result["candidates"], 1)
        self.assertEqual(state["pushed"], {})

    def test_notifier_real_channel_dedupes(self):
        selected = [it for it in scorer.split_selected(
            scorer.score_items(
                collector.collect(self.config, mode="mock", now=MOCK_NOW, base_dir=PIPELINE_DIR)[0],
                settings=self.settings, now=MOCK_NOW, force_rule=True,
            ), self.settings,
        )[0]]
        state = {"seen": {}, "pushed": {}}
        settings = dict(self.settings)
        settings["notify_max_per_run"] = 10
        n = Notifier(settings, env={"BARK_URL": "https://example.invalid/push"})
        sent_calls: list[tuple[str, str]] = []
        n._send = lambda channel, item: sent_calls.append((channel, item["id"]))  # type: ignore[method-assign]
        first = n.notify(selected, state, MOCK_NOW)
        self.assertFalse(first["dry_run"])
        self.assertEqual(first["sent"], len(sent_calls))
        self.assertGreaterEqual(first["sent"], 1)
        self.assertEqual(len(state["pushed"]), first["sent"])
        second = n.notify(selected, state, MOCK_NOW)
        self.assertEqual(second["candidates"], 0)
        self.assertEqual(second["sent"], 0)
        self.assertEqual(len(sent_calls), first["sent"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
