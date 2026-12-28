#!/usr/bin/env python3
"""Lightweight AIHOT-style feed pipeline: collect -> dedupe -> filter -> score -> cluster -> static JSON."""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from collector import (
    collect,
    dedupe_items,
    iso,
    load_sources,
    normalize_title,
    normalize_url,
    parse_datetime,
    tier_rank,
    utcnow,
)
from notifier import Notifier
import scorer
import fulltext
from scorer import clip, score_items, split_selected

LOG = logging.getLogger("aihot.main")

BEIJING = timezone(timedelta(hours=8))
MOCK_NOW = datetime(2026, 12, 28, 6, 0, tzinfo=BEIJING)
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = Path(__file__).resolve().parent / "sources.json"
DEFAULT_DATA_DIR = REPO_ROOT / "data"

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "onto", "over",
    "under", "about", "above", "below", "between", "through", "during", "after",
    "before", "without", "within", "along", "across", "behind", "beyond",
    "are", "was", "were", "been", "being", "has", "have", "had", "does", "did",
    "will", "would", "could", "should", "can", "may", "might", "must", "not",
    "new", "study", "studies", "research", "paper", "preprint", "article",
    "analysis", "approach", "method", "methods", "results", "reveals", "reveal",
    "using", "used", "use", "via", "how", "what", "why", "when", "where", "who",
    "its", "their", "our", "your", "they", "them", "then", "than", "also", "but",
    "more", "most", "less", "least", "such", "only", "just", "very", "much",
    "many", "some", "any", "all", "each", "both", "other", "another", "first",
    "one", "two", "three", "out", "off", "per", "among", "toward", "towards",
}


# ---------------------------------------------------------------------------
# state
# ---------------------------------------------------------------------------

def default_state() -> dict[str, Any]:
    return {"version": 1, "updated_at": "", "seen": {}, "pushed": {}}


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return default_state()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        if not isinstance(state, dict):
            raise ValueError("state is not an object")
    except Exception as exc:
        LOG.warning("state file unreadable (%s); starting fresh", exc)
        return default_state()
    state.setdefault("version", 1)
    state.setdefault("seen", {})
    state.setdefault("pushed", {})
    if not isinstance(state["seen"], dict):
        state["seen"] = {}
    if not isinstance(state["pushed"], dict):
        state["pushed"] = {}
    return state


def atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def purge_state(state: dict[str, Any], now: datetime, retention_days: int) -> None:
    cutoff = now - timedelta(days=max(1, retention_days))
    for key in list(state["seen"].keys()):
        entry = state["seen"].get(key) or {}
        stamp = parse_datetime(entry.get("last_seen")) or parse_datetime(entry.get("published_at"))
        if stamp is not None and stamp < cutoff:
            del state["seen"][key]
    for key in list(state["pushed"].keys()):
        stamp = parse_datetime(state["pushed"].get(key))
        if stamp is not None and stamp < cutoff:
            del state["pushed"][key]


# ---------------------------------------------------------------------------
# clustering
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _tokens(title: str) -> set[str]:
    s = normalize_title(title or "")
    words = re.findall(r"[a-z0-9]+", s)
    tokens = {w for w in words if len(w) >= 3 and w not in STOPWORDS}
    for run in re.findall(r"[\u4e00-\u9fff]+", s):
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _versions(title: str) -> set[str]:
    return set(re.findall(r"\b\d+(?:\.\d+){1,3}\b", title or ""))


def _compatible_versions(a: str, b: str) -> bool:
    va, vb = _versions(a), _versions(b)
    if not va or not vb:
        return True
    return bool(va & vb)


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _cluster_key_norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")


def should_merge(a: dict[str, Any], b: dict[str, Any]) -> bool:
    ka = _cluster_key_norm(a.get("cluster_key"))
    kb = _cluster_key_norm(b.get("cluster_key"))
    if ka and kb and ka == kb:
        return True
    if not _compatible_versions(str(a.get("title") or ""), str(b.get("title") or "")):
        return False
    ta, tb = _tokens(str(a.get("title") or "")), _tokens(str(b.get("title") or ""))
    if len(ta) < 2 or len(tb) < 2:
        return False
    if _jaccard(ta, tb) < 0.55:
        return False
    tags_a = set(a.get("matched_terms") or [])
    tags_b = set(b.get("matched_terms") or [])
    return bool(tags_a & tags_b)


def _rep_key(item: dict[str, Any]) -> tuple[Any, ...]:
    pub = parse_datetime(item.get("published_at")) or datetime.max.replace(tzinfo=timezone.utc)
    return (
        -float(item.get("score") or 0),
        tier_rank((item.get("source") or {}).get("tier")),
        pub,
        str(item.get("id") or ""),
    )


def _sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
    pub = parse_datetime(item.get("published_at")) or datetime.min.replace(tzinfo=timezone.utc)
    return (-float(item.get("score") or 0), -pub.timestamp(), str(item.get("id") or ""))


def cluster_and_select(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Union selected items into events; return representative feed items and cluster metadata."""
    if not items:
        return [], []
    uf = UnionFind(len(items))
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if should_merge(items[i], items[j]):
                uf.union(i, j)
    groups: dict[int, list[int]] = defaultdict(list)
    for idx in range(len(items)):
        groups[uf.find(idx)].append(idx)

    reps: list[dict[str, Any]] = []
    clusters: list[dict[str, Any]] = []
    for idxs in groups.values():
        members = [copy.deepcopy(items[i]) for i in idxs]
        rep = sorted(members, key=_rep_key)[0]
        canonical = (_cluster_key_norm(rep.get("cluster_key"))
                     or _cluster_key_norm(rep.get("title")) or ("item-" + str(rep.get("id") or "")))[:80]
        sources: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for m in sorted(
            members,
            key=lambda x: (
                tier_rank((x.get("source") or {}).get("tier")),
                -float(x.get("score") or 0),
                parse_datetime(x.get("published_at")) or datetime.max.replace(tzinfo=timezone.utc),
            ),
        ):
            url = str(m.get("url") or "")
            if url in seen_urls:
                continue
            seen_urls.add(url)
            src = m.get("source") or {}
            sources.append({
                "id": src.get("id"),
                "name": src.get("name"),
                "tier": src.get("tier"),
                "title": m.get("title"),
                "url": url,
                "published_at": m.get("published_at"),
            })
        for m in members:
            m["cluster_key"] = canonical
        rep["cluster_key"] = canonical
        rep["cluster_size"] = len({str(m.get("hash")) for m in members})
        rep["sources"] = sources
        rep["cluster_item_ids"] = [str(m.get("id")) for m in members]
        reps.append(rep)
        clusters.append({
            "cluster_key": canonical,
            "representative_id": rep.get("id"),
            "item_ids": [str(m.get("id")) for m in members],
            "size": len(members),
            "source_count": len({str((m.get("source") or {}).get("id")) for m in members}),
            "score": rep.get("score"),
        })
    reps.sort(key=_sort_key)
    clusters.sort(key=lambda c: (-float(c.get("score") or 0), str(c.get("cluster_key") or "")))
    return reps, clusters


# ---------------------------------------------------------------------------
# feed assembly
# ---------------------------------------------------------------------------

def build_pool(state: dict[str, Any], now: datetime, window_days: int) -> list[dict[str, Any]]:
    since = now - timedelta(days=window_days)
    future = now + timedelta(days=1)
    entries = [
        e for e in state.get("seen", {}).values()
        if e.get("status") == "selected" and isinstance(e.get("item"), dict)
    ]
    entries.sort(key=lambda e: (
        -float((e.get("item") or {}).get("score") or 0),
        tier_rank(((e.get("item") or {}).get("source") or {}).get("tier")),
    ))
    pool: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for entry in entries:
        it = entry["item"]
        pub = parse_datetime(it.get("published_at"))
        if pub is not None and (pub < since or pub > future):
            continue
        url_key = normalize_url(str(it.get("url") or ""))
        title_key = normalize_title(str(it.get("title") or ""))
        if (url_key and url_key in seen_urls) or (title_key and title_key in seen_titles):
            continue
        if url_key:
            seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        pool.append(it)
    return pool


def build_overview(reps: list[dict[str, Any]], now: datetime, window_days: int) -> dict[str, Any]:
    counts = {"sleep_anesthesia": 0, "ai_neuro": 0, "both": 0}
    tag_counter: Counter[str] = Counter()
    for it in reps:
        cat = it.get("category")
        counts[cat if cat in counts else "ai_neuro"] += 1
        for tag in it.get("tags") or []:
            if tag:
                tag_counter[str(tag)] += 1
    bj = now.astimezone(BEIJING)
    summary = (
        f"过去 {window_days} 天共收录 {len(reps)} 条："
        f"睡眠与麻醉 {counts['sleep_anesthesia']} 条，"
        f"AI + 神经 {counts['ai_neuro']} 条，交叉 {counts['both']} 条。"
    )
    return {
        "title": "DNDLab · 睡眠与神经 AI 资讯",
        "date": bj.strftime("%Y-%m-%d"),
        "summary": summary,
        "total": len(reps),
        "counts": counts,
        "top_tags": [tag for tag, _ in tag_counter.most_common(8)],
        "headline_ids": [str(it.get("id")) for it in reps[:3]],
    }


def apply_daily_quota(scored: list[dict[str, Any]], settings: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Select items with a minimum daily volume.

    Primary selection uses the normal score threshold. If fewer than
    min_daily_selected items are selected, relevant candidates that merely
    missed the threshold (drop_reason low_score) can be promoted as clearly
    marked backfill items. max_daily_selected caps a single run's selection.
    """
    selected, dropped = split_selected(scored, settings)
    selected_ids = {str(it.get("id")) for it in selected}
    for it in selected:
        it["selection_tier"] = "standard"
    min_daily = max(0, int(settings.get("min_daily_selected") or 5))
    backfill_min = float(settings.get("backfill_min_score") or 4.0)

    def rank(it: dict[str, Any]) -> tuple[Any, ...]:
        return (
            -float(it.get("score") or 0),
            -float(it.get("impact_score") or 0),
            str(it.get("published_at") or ""),
        )

    need = max(0, min_daily - len(selected))
    backfilled: list[dict[str, Any]] = []
    if need:
        candidates = sorted([
            it for it in dropped
            if str(it.get("id")) not in selected_ids
            and it.get("relevant")
            and float(it.get("score") or 0) >= backfill_min
            and (it.get("drop_reason") or "") in ("", "low_score")
        ], key=rank)
        for it in candidates[:need]:
            it["drop_reason"] = ""
            it["selection_tier"] = "backfill"
            selected.append(it)
            selected_ids.add(str(it.get("id")))
            backfilled.append(it)
        if backfilled:
            dropped = [it for it in dropped if str(it.get("id")) not in selected_ids]

    max_daily = int(settings.get("max_daily_selected") or 0)
    capped = 0
    if max_daily > 0 and len(selected) > max_daily:
        selected.sort(key=rank)
        rest = selected[max_daily:]
        selected = selected[:max_daily]
        for it in rest:
            it["selection_tier"] = ""
            it["drop_reason"] = it.get("drop_reason") or "daily_cap"
        dropped.extend(rest)
        dropped.sort(key=rank)
        capped = len(rest)

    meta = {
        "minimum": min_daily,
        "maximum": max_daily,
        "standard_new": sum(1 for it in selected if it.get("selection_tier") == "standard"),
        "backfill_new": sum(1 for it in selected if it.get("selection_tier") == "backfill"),
        "capped": capped,
        "shortfall": max(0, min_daily - len(selected)),
    }
    return selected, dropped, meta


def run_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    sources_path = Path(args.sources).resolve()
    config = load_sources(sources_path)
    settings = config.setdefault("settings", {})
    if args.window_days:
        settings["window_days"] = int(args.window_days)
    window_days = int(settings.get("window_days") or 3)

    if args.now:
        now = parse_datetime(args.now)
        if now is None:
            raise SystemExit(f"--now is not a valid date: {args.now}")
    elif args.mock:
        now = MOCK_NOW
    else:
        now = utcnow()
    mode = "mock" if args.mock else "live"

    items, collect_stats = collect(
        config,
        mode=mode,
        now=now,
        base_dir=sources_path.parent,
        only_sources=args.only_source or None,
        max_sources=args.max_sources,
        max_items_per_source=args.max_items_per_source,
        timeout_override=args.timeout,
    )
    items = [it for it in items if _within_window(it, now, window_days)]
    deduped, removed_duplicates = dedupe_items(items)
    since = now - timedelta(days=window_days)
    del since  # window handled above and in build_pool

    data_dir = Path(args.data_dir).resolve()
    state_path = data_dir / "state.json"
    feed_path = data_dir / "feed.json"
    state = default_state() if args.reset_state else load_state(state_path)

    # Mark previously seen items from this fetch as recently seen.
    for it in deduped:
        entry = state["seen"].get(it["hash"])
        if entry is not None:
            entry["last_seen"] = iso(now)

    new_items = [it for it in deduped if it["hash"] not in state["seen"]]
    LOG.info("collected=%d after_window=%d deduped=%d removed_duplicates=%d new=%d",
             collect_stats.get("fetched_raw", 0), len(items), len(deduped), removed_duplicates, len(new_items))

    scored = score_items(new_items, settings=settings, now=now, force_rule=bool(args.no_llm))
    selected_new, dropped_new, quota = apply_daily_quota(scored, settings)
    selected_ids = {str(it.get("id")) for it in selected_new}

    for it in scored:
        entry = state["seen"].setdefault(it["hash"], {"first_seen": iso(now)})
        selected = str(it.get("id")) in selected_ids
        entry.update({
            "hash": it["hash"],
            "url": it["url"],
            "title": it["title"],
            "published_at": it.get("published_at"),
            "category": it.get("category"),
            "score": it.get("score"),
            "scoring": it.get("scoring"),
            "last_seen": iso(now),
            "status": "selected" if selected else "dropped",
            "drop_reason": it.get("drop_reason") or "",
            "selection_tier": it.get("selection_tier") or "",
        })
        if selected:
            entry["item"] = it
        else:
            entry.pop("item", None)

    if not new_items:
        LOG.info("no new items to score (all seen already)")

    pool = build_pool(state, now, window_days)
    overview_targets = [
        it for it in pool
        if not (
            it.get("overview_scoring") == "llm"
            and str(it.get("overview_zh") or "").strip()
            and int(it.get("overview_version") or 0) >= scorer.OVERVIEW_VERSION
        )
    ]
    full_text_map: dict[str, dict[str, Any]] = {}
    if overview_targets and (os.environ.get("DEEPSEEK_API_KEY") or "").strip() and not args.no_llm:
        max_ft = int(settings.get("fulltext_max_items") or 10)
        ft_timeout = float(settings.get("fulltext_timeout") or 20)
        full_text_map = fulltext.fetch_full_texts(
            overview_targets[: max(0, max_ft)],
            settings=settings,
            timeout=ft_timeout,
            ua=str(settings.get("user_agent") or fulltext.DEFAULT_UA),
        )
    scorer.enrich_overviews(
        pool, settings=settings, now=now, force_rule=bool(args.no_llm),
        full_text_map=full_text_map,
    )
    for it in pool:
        entry = state["seen"].get(it.get("hash"))
        if entry is not None:
            entry["item"] = it
    reps, clusters = cluster_and_select(pool)

    scoring_modes = {str(it.get("scoring") or "") for it in reps}
    if not scoring_modes:
        scoring_mode = "none"
    elif scoring_modes == {"llm"}:
        scoring_mode = "llm"
    elif scoring_modes == {"rule"}:
        scoring_mode = "rule"
    else:
        scoring_mode = "mixed"

    stats = {
        "mode": mode,
        "sources_configured": collect_stats.get("sources_configured", 0),
        "sources_attempted": collect_stats.get("sources_attempted", 0),
        "sources_ok": collect_stats.get("sources_ok", 0),
        "sources_failed": collect_stats.get("sources_failed", 0),
        "sources_skipped": collect_stats.get("sources_skipped", 0),
        "fetched_raw": collect_stats.get("fetched_raw", 0),
        "normalized": collect_stats.get("normalized", 0),
        "after_window": len(items),
        "deduped": len(deduped),
        "removed_duplicates": removed_duplicates,
        "new_scored": len(scored),
        "selected_new": len(selected_new),
        "daily_quota": quota,
        "dropped_new": len(dropped_new),
        "selected_pool": len(pool),
        "clusters": len(clusters),
        "items": len(reps),
        "scoring": scoring_mode,
        "errors": collect_stats.get("errors", []),
        "llm": {
            "configured": bool((os.environ.get("DEEPSEEK_API_KEY") or "").strip()),
            "model": scorer.llm_model_name(settings),
            "base_url": scorer.llm_base_url(settings),
            "errors": list(scorer.LAST_LLM_ERRORS),
        },
        "overview": {
            "llm": sum(1 for it in reps if it.get("overview_scoring") == "llm"),
            "rule": sum(1 for it in reps if it.get("overview_scoring") == "rule"),
            "errors": list(scorer.LAST_OVERVIEW_ERRORS),
        },
        "fulltext": {
            "fetched": len(full_text_map),
            "full": sum(1 for x in full_text_map.values() if x.get("status") == "full"),
            "abstract": sum(1 for x in full_text_map.values() if x.get("status") == "abstract"),
            "errors": sorted({e for x in full_text_map.values() for e in (x.get("errors") or [])})[:10],
        },
    }
    overview = build_overview(reps, now, window_days)
    feed = {
        "generated_at": iso(now),
        "version": 1,
        "mode": mode,
        "scoring": scoring_mode,
        "window_days": window_days,
        "overview": overview,
        "items": reps,
        "clusters": clusters,
        "stats": stats,
    }

    notify_result: dict[str, Any] = {"enabled": False}
    if not args.no_notify:
        notifier = Notifier(settings)
        notify_result = notifier.notify(reps, state, now)
        LOG.info("notify: dry_run=%s channels=%s candidates=%s sent=%s",
                 notify_result.get("dry_run"), notify_result.get("channels"),
                 notify_result.get("candidates"), notify_result.get("sent"))
    else:
        LOG.info("notify: disabled by --no-notify")

    purge_state(state, now, int(settings.get("state_retention_days") or 14))
    state["version"] = 1
    state["updated_at"] = iso(now)
    atomic_write_json(state_path, state)
    atomic_write_json(feed_path, feed)
    LOG.info("wrote %s (%d items) and %s", feed_path, len(reps), state_path)

    print(json.dumps({
        "mode": mode,
        "scoring": scoring_mode,
        "items": len(reps),
        "clusters": len(clusters),
        "selected_new": len(selected_new),
        "dropped_new": len(dropped_new),
        "feed": str(feed_path),
        "state": str(state_path),
        "notify": {"enabled": notify_result.get("enabled"), "dry_run": notify_result.get("dry_run"),
                   "sent": notify_result.get("sent", 0)},
    }, ensure_ascii=False))
    return feed


def _within_window(item: dict[str, Any], now: datetime, window_days: int) -> bool:
    pub = parse_datetime(item.get("published_at"))
    if pub is None:
        return True
    return (now - timedelta(days=window_days)) <= pub <= (now + timedelta(days=1))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lightweight AIHOT feed pipeline for DNDLab")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mock", action="store_true", help="use bundled fixtures and a fixed clock (offline)")
    mode.add_argument("--live", action="store_true", help="fetch live public sources (default when no flag)")
    parser.add_argument("--sources", default=str(DEFAULT_SOURCES), help="path to sources.json")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help="output directory for feed.json / state.json")
    parser.add_argument("--no-notify", action="store_true", help="disable Bark/ntfy/Telegram push (even if configured)")
    parser.add_argument("--no-llm", action="store_true", help="force rule-based scoring even if DEEPSEEK_API_KEY exists")
    parser.add_argument("--reset-state", action="store_true", help="ignore state.json and re-score every item in the current window")
    parser.add_argument("--only-source", action="append", default=[], help="limit to a source id (repeatable)")
    parser.add_argument("--max-sources", type=int, default=None, help="limit number of sources")
    parser.add_argument("--max-items-per-source", type=int, default=None, help="limit items taken from each source")
    parser.add_argument("--timeout", type=float, default=None, help="per-source HTTP timeout in seconds")
    parser.add_argument("--now", default=None, help="override clock, ISO-8601 (for tests/debugging)")
    parser.add_argument("--window-days", type=int, default=None, help="override the recency window")
    parser.add_argument("--verbose", "-v", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        run_pipeline(args)
    except SystemExit:
        raise
    except Exception as exc:
        LOG.exception("pipeline failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
