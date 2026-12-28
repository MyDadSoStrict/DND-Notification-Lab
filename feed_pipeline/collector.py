#!/usr/bin/env python3
"""Collect, normalize and pre-dedupe feed items.

Only the Python standard library is used.  Each source is fetched in isolation:
a failing source is logged and skipped, never aborting the whole run.
"""
from __future__ import annotations

import email.utils
import gzip
import hashlib
import html
import json
import logging
import re
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LOG = logging.getLogger("aihot.collector")

MAX_SNIPPET = 2000
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "igshid",
    "ref_src", "ref_url", "spm", "sc_channel",
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_datetime(value: Any) -> datetime | None:
    """Parse RFC-822 / ISO-8601 / plain dates into an aware UTC datetime."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%b %d, %Y", "%Y-%m", "%Y"):
        try:
            dt = datetime.strptime(s[:len(fmt) + 4], fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def strip_html(text: Any) -> str:
    if text is None:
        return ""
    s = str(text)
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s)
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def normalize_title(title: str) -> str:
    s = unicodedata.normalize("NFKC", title or "").lower()
    # Keep letters, digits and CJK; everything else becomes a single space.
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()
        if not scheme or not host:
            return raw
        port = parts.port
        netloc = host
        if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
            netloc = f"{host}:{port}"
        if parts.username:
            netloc = f"{parts.username}@{netloc}"
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        query = [(k, v) for k, v in query if k.lower() not in TRACKING_PARAMS]
        path = parts.path or "/"
        if path != "/":
            path = path.rstrip("/")
        return urllib.parse.urlunsplit((scheme, netloc, path, urllib.parse.urlencode(query), ""))
    except Exception:
        return raw


def make_hash(url: str, title: str) -> str:
    base = normalize_url(url)
    if not base:
        base = "title:" + normalize_title(title)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def slugify(text: str, max_words: int = 8) -> str:
    s = unicodedata.normalize("NFKC", text or "").lower()
    words = re.findall(r"[a-z0-9]+", s)
    if words:
        return "-".join(words[:max_words])[:80]
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", s)
    if cjk:
        return "-".join(cjk)[:80]
    return ""


def tier_rank(tier: str | None) -> int:
    return {"T1": 0, "T1.5": 1, "T1_5": 1, "T2": 2}.get(str(tier or "T2"), 2)


# ---------------------------------------------------------------------------
# RSS / Atom / RDF parser
# ---------------------------------------------------------------------------

def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def parse_rss(data: bytes) -> list[dict[str, Any]]:
    """Parse RSS 2.0, RSS 1.0/RDF and Atom into simple raw dicts."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        LOG.warning("RSS parse error: %s", exc)
        return []

    raws: list[dict[str, Any]] = []
    for el in root.iter():
        if _local_name(el.tag) not in ("item", "entry"):
            continue
        title = ""
        link = ""
        descs: list[str] = []
        published = ""
        for child in list(el):
            name = _local_name(child.tag)
            if name == "title" and not title:
                title = "".join(child.itertext())
            elif name == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").lower()
                text = "".join(child.itertext()).strip()
                if href and rel in ("alternate", "", "http://www.iana.org/assignments/relation/alternate") and not link:
                    link = href
                elif text.startswith(("http://", "https://")) and not link:
                    link = text
            elif name in ("description", "summary", "content", "encoded", "subtitle"):
                text = "".join(child.itertext())
                if text.strip():
                    descs.append(text)
            elif name in ("pubdate", "published", "updated", "date", "created", "issued") and not published:
                published = "".join(child.itertext()).strip()
        if not link:
            # RSS 1.0 stores the URL in rdf:about when <link> is absent.
            for key, value in el.attrib.items():
                if key.endswith("}about") and str(value).startswith(("http://", "https://")):
                    link = value
                    break
        if not link:
            # guid is sometimes the permalink.
            for child in list(el):
                if _local_name(child.tag) == "guid":
                    text = "".join(child.itertext()).strip()
                    if text.startswith(("http://", "https://")):
                        link = text
                    break
        if not title and not link:
            continue
        raws.append({
            "title": strip_html(title),
            "link": link.strip(),
            "summary": strip_html(max(descs, key=len)) if descs else "",
            "published": published,
        })
    return raws


# ---------------------------------------------------------------------------
# JSON APIs: Europe PMC and Hacker News Algolia
# ---------------------------------------------------------------------------

def _raw_from_europepmc(doc: dict[str, Any]) -> list[dict[str, Any]]:
    results = ((doc or {}).get("resultList") or {}).get("result") or []
    raws: list[dict[str, Any]] = []
    for r in results:
        title = strip_html(r.get("title") or "")
        if not title:
            continue
        doi = (r.get("doi") or "").strip()
        pmid = str(r.get("pmid") or "").strip()
        rid = str(r.get("id") or pmid).strip()
        src = str(r.get("source") or "MED").strip()
        if doi:
            link = f"https://doi.org/{doi}"
        elif rid:
            link = f"https://europepmc.org/article/{src}/{rid}"
        else:
            continue
        pub = (r.get("firstPublicationDate") or r.get("electronicPublicationDate")
               or r.get("firstIndexDate") or r.get("pubYear") or "")
        journal = r.get("journalTitle") or ""
        authors = r.get("authorString") or ""
        abstract = strip_html(r.get("abstractText") or "")
        meta = []
        if journal:
            meta.append(f"期刊：{journal}")
        if authors:
            meta.append(f"作者：{authors}")
        if pub:
            meta.append(f"日期：{pub}")
        summary = "；".join(meta) + ("。" + abstract if abstract else "")
        raws.append({
            "title": title, "link": link, "summary": summary, "published": pub,
            "pmid": pmid, "pmcid": str(r.get("pmcid") or ""), "doi": doi,
        })
    return raws


def _raw_from_hn(doc: dict[str, Any]) -> list[dict[str, Any]]:
    hits = (doc or {}).get("hits") or []
    raws: list[dict[str, Any]] = []
    for hit in hits:
        title = strip_html(hit.get("title") or hit.get("story_title") or "")
        if not title:
            continue
        object_id = hit.get("objectID") or hit.get("story_id") or ""
        link = (hit.get("url") or hit.get("story_url") or "").strip()
        if not link and object_id:
            link = f"https://news.ycombinator.com/item?id={object_id}"
        if not link:
            continue
        points = hit.get("points")
        comments = hit.get("num_comments")
        author = hit.get("author") or ""
        story = strip_html(hit.get("story_text") or "")
        summary = f"Hacker News 讨论：{points if points is not None else '—'} points，{comments if comments is not None else '—'} comments"
        if author:
            summary += f"，作者 {author}"
        summary += "。"
        if story:
            summary += " " + story
        pub = hit.get("created_at_i") or hit.get("created_at") or ""
        raws.append({"title": title, "link": link, "summary": summary, "published": pub})
    return raws


def http_get(url: str, timeout: float, user_agent: str, max_bytes: int = 4_000_000) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/json, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(max_bytes)
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding:
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        return raw


# ---------------------------------------------------------------------------
# per-source fetch
# ---------------------------------------------------------------------------

def _fetch_live_raw(source: dict[str, Any], settings: dict[str, Any], now: datetime,
                    max_items: int, timeout: float) -> list[dict[str, Any]]:
    kind = source.get("kind")
    ua = str(settings.get("user_agent") or "DNDLab-AIHOT-Feed/0.1")
    if kind == "rss":
        url = source.get("url") or ""
        if not url:
            return []
        return parse_rss(http_get(url, timeout, ua))
    if kind == "europepmc":
        base = source.get("url") or settings.get("europepmc_url") or ""
        query = source.get("query") or ""
        if not base or not query:
            return []
        params = urllib.parse.urlencode({
            "query": query,
            "format": "json",
            "pageSize": str(max(1, min(int(max_items), 100))),
            "resultType": "core",
            "sort": "P_PDATE_D desc",
        })
        data = http_get(base + "?" + params, timeout, ua)
        return _raw_from_europepmc(json.loads(data.decode("utf-8", "replace")))
    if kind == "hn_algolia":
        base = source.get("url") or settings.get("hn_algolia_url") or ""
        queries = source.get("queries") or []
        if not base or not queries:
            return []
        window_days = int(settings.get("window_days") or 3)
        since = now - timedelta(days=window_days + 1)
        per_query = max(2, min(10, int(max_items)))
        seen: set[str] = set()
        raws: list[dict[str, Any]] = []
        for q in queries:
            if len(raws) >= max_items:
                break
            params = urllib.parse.urlencode({
                "query": q,
                "tags": "story",
                "hitsPerPage": str(per_query),
                "numericFilters": f"created_at_i>{int(since.timestamp())}",
            })
            try:
                doc = json.loads(http_get(base + "?" + params, timeout, ua).decode("utf-8", "replace"))
            except Exception as exc:  # one bad query should not lose the others
                LOG.warning("HN query %r failed: %s", q, exc)
                continue
            for raw in _raw_from_hn(doc):
                key = normalize_url(raw.get("link") or "") or normalize_title(raw.get("title") or "")
                if key in seen:
                    continue
                seen.add(key)
                raws.append(raw)
                if len(raws) >= max_items:
                    break
        return raws
    LOG.warning("unsupported source kind %r for %s", kind, source.get("id"))
    return []


def _parse_fixture(kind: str, path: Path) -> list[dict[str, Any]]:
    data = path.read_bytes()
    if kind == "rss":
        return parse_rss(data)
    doc = json.loads(data.decode("utf-8"))
    if kind == "europepmc":
        return _raw_from_europepmc(doc)
    if kind == "hn_algolia":
        return _raw_from_hn(doc)
    return []


def _build_item(raw: dict[str, Any], source: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    title = strip_html(raw.get("title") or "")
    link = normalize_url(raw.get("link") or "")
    if not title or not link.startswith(("http://", "https://")):
        return None
    summary = strip_html(raw.get("summary") or "")[:MAX_SNIPPET]
    published = parse_datetime(raw.get("published"))
    inferred = published is None
    if published is None:
        published = now
    hash_ = make_hash(link, title)
    return {
        "id": "i_" + hash_[:16],
        "hash": hash_,
        "title": title,
        "url": link,
        "summary": summary,
        "published_at": iso(published),
        "date_inferred": inferred,
        "fetched_at": iso(now),
        "source_id": source.get("id", ""),
        "source_name": source.get("name", source.get("id", "")),
        "source_kind": source.get("kind", ""),
        "source_tier": source.get("tier", "T2"),
        "source_homepage": source.get("homepage", "") or source.get("url", ""),
        "source_url": source.get("url", ""),
        "source_tags": list(source.get("tags") or []),
        "item_type_hint": source.get("item_type"),
        "category_hint": source.get("default_category"),
        "force_include": bool(source.get("force_include", False)),
        "pmid": raw.get("pmid") or "",
        "pmcid": raw.get("pmcid") or "",
        "doi": raw.get("doi") or "",
    }


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------

def load_sources(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    if not isinstance(cfg, dict) or not isinstance(cfg.get("sources"), list):
        raise ValueError(f"invalid sources config: {path}")
    return cfg


def collect(
    config: dict[str, Any],
    *,
    mode: str,
    now: datetime,
    base_dir: str | Path,
    only_sources: list[str] | None = None,
    max_sources: int | None = None,
    max_items_per_source: int | None = None,
    timeout_override: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return normalized items and collection stats.

    mode: "mock" reads fixtures declared on sources; "live" performs network requests.
    """
    if mode not in ("mock", "live"):
        raise ValueError("mode must be 'mock' or 'live'")
    settings = config.get("settings") or {}
    base = Path(base_dir)
    timeout = float(timeout_override or settings.get("timeout_seconds") or 15)
    sources = [s for s in (config.get("sources") or []) if s.get("enabled", True)]
    if only_sources:
        wanted = set(only_sources)
        sources = [s for s in sources if s.get("id") in wanted]
    if max_sources:
        sources = sources[: int(max_sources)]

    items: list[dict[str, Any]] = []
    stats: dict[str, Any] = {
        "sources_configured": len(config.get("sources") or []),
        "sources_attempted": 0,
        "sources_ok": 0,
        "sources_failed": 0,
        "sources_skipped": 0,
        "fetched_raw": 0,
        "normalized": 0,
        "errors": [],
    }

    for source in sources:
        sid = str(source.get("id") or "?")
        kind = source.get("kind")
        default_limit = int(source.get("max_items") or settings.get("max_items_per_source") or 20)
        limit = int(max_items_per_source or default_limit)
        try:
            if mode == "mock":
                fixture = source.get("fixture")
                if not fixture:
                    stats["sources_skipped"] += 1
                    continue
                path = base / fixture
                if not path.is_file():
                    raise FileNotFoundError(f"fixture missing: {path}")
                raws = _parse_fixture(kind, path)
            else:
                stats["sources_attempted"] += 1
                raws = _fetch_live_raw(source, settings, now, limit, timeout)
            raws = raws[:limit]
            stats["fetched_raw"] += len(raws)
            local_hashes: set[str] = set()
            kept = 0
            for raw in raws:
                item = _build_item(raw, source, now)
                if item is None:
                    continue
                if item["hash"] in local_hashes:
                    continue
                local_hashes.add(item["hash"])
                items.append(item)
                kept += 1
            stats["normalized"] += kept
            if mode == "live":
                stats["sources_ok"] += 1
        except Exception as exc:
            if mode == "live":
                stats["sources_failed"] += 1
            msg = f"{sid}: {type(exc).__name__}: {exc}"
            stats["errors"].append(msg)
            LOG.warning("source %s failed: %s", sid, exc)

    return items, stats


def dedupe_items(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Global URL / normalized-title dedupe. Keeps the highest-tier source first."""
    # Prefer high-tier sources, then newer items (stable sorts, newest first before tier).
    ordered = sorted(items, key=lambda it: it.get("published_at") or "", reverse=True)
    ordered.sort(key=lambda it: tier_rank(it.get("source_tier")))
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    out: list[dict[str, Any]] = []
    for it in ordered:
        url_key = normalize_url(it.get("url") or "")
        title_key = normalize_title(it.get("title") or "")
        if (url_key and url_key in seen_urls) or (title_key and title_key in seen_titles):
            continue
        if url_key:
            seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        out.append(it)
    # Restore a stable, useful order (newest first).
    out.sort(key=lambda it: (it.get("published_at") or "", it.get("id") or ""), reverse=True)
    return out, len(items) - len(out)
