#!/usr/bin/env python3
"""Best-effort full-text retrieval for selected feed items.

Sources handled:
  * arXiv: HTML (arxiv.org/html, ar5iv fallback)
  * bioRxiv / medRxiv: PDF, extracted with pypdf
  * DOI / Europe PMC: open-access fullTextXML when a PMCID is available
  * Any other public web page: lightweight HTML paragraph extraction
  * Fallback: the RSS/API summary text

Only selected items are fetched by main.py; failures never abort the pipeline.
"""
from __future__ import annotations

import gzip
import html
import io
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

LOG = logging.getLogger("aihot.fulltext")

DEFAULT_UA = "Mozilla/5.0 (compatible; DNDLab-AIHOT-Feed/0.2)"
MAX_DOWNLOAD_BYTES = 30_000_000
SKIP_HOSTS = {
    "news.ycombinator.com", "reddit.com", "www.reddit.com", "old.reddit.com",
    "bsky.app", "twitter.com", "x.com", "youtube.com", "www.youtube.com",
    "youtu.be",
}


def _clip(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


def _clean_text(text: str) -> str:
    s = html.unescape(text or "")
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _strip_tags(text: str) -> str:
    s = re.sub(r"(?s)<!--.*?-->", " ", text or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return _clean_text(s)


def _get(url: str, timeout: float, ua: str = DEFAULT_UA,
         max_bytes: int = MAX_DOWNLOAD_BYTES) -> tuple[bytes, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/pdf,application/xml,text/xml,*/*",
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
        return raw, (resp.headers.get("Content-Type") or "")


def html_to_text(raw: bytes | str, max_chars: int = 18000) -> str:
    """Very small readability-style extractor (stdlib only)."""
    if isinstance(raw, bytes):
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError:
            s = raw.decode("latin-1", "replace")
    else:
        s = raw
    s = re.sub(r"(?is)<(script|style|noscript|svg|canvas|template)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<!--.*?-->", " ", s)

    def paragraphs(fragment: str) -> str:
        fragment = re.sub(r"(?is)<(nav|footer|aside|header|form|button)[^>]*>.*?</\1>", " ", fragment)
        blocks = re.findall(
            r"(?is)<(p|h1|h2|h3|h4|li|blockquote|figcaption)\b[^>]*>(.*?)</\1>",
            fragment,
        )
        out: list[str] = []
        seen: set[str] = set()
        for _tag, body in blocks:
            text = _strip_tags(body)
            if len(text) >= 40 and text not in seen:
                seen.add(text)
                out.append(text)
        return "\n".join(out)

    region = ""
    article = re.search(r"(?is)<article\b[^>]*>(.*?)</article>", s)
    if article and len(_strip_tags(article.group(1))) >= 700:
        region = article.group(1)
    if not region:
        main = re.search(r"(?is)<main\b[^>]*>(.*?)</main>", s)
        if main and len(_strip_tags(main.group(1))) >= 700:
            region = main.group(1)
    text = paragraphs(region) if region else ""
    if len(text) < 500:
        text = paragraphs(s)
    if len(text) < 300:
        for pattern in (
            r'(?is)<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']',
            r'(?is)<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']',
        ):
            meta = re.search(pattern, s)
            if meta:
                text = _clean_text(meta.group(1))
                break
    return _clip(text, max_chars)


def pdf_to_text(data: bytes, max_chars: int = 18000) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        LOG.warning("pypdf is not installed; cannot extract PDF full text")
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        LOG.warning("PDF open failed: %s", exc)
        return ""
    texts: list[str] = []
    total = 0
    for index, page in enumerate(reader.pages):
        if index >= 60 or total > max_chars * 2:
            break
        try:
            text = page.extract_text() or ""
        except Exception:
            continue
        if text.strip():
            texts.append(text)
            total += len(text)
    return _clip("\n".join(texts), max_chars)


def _extract_xml_text(raw: bytes, max_chars: int = 18000) -> str:
    try:
        root = ET.fromstring(raw)
        text = " ".join(t.strip() for t in root.itertext() if t.strip())
    except ET.ParseError:
        text = _strip_tags(raw.decode("utf-8", "replace"))
    return _clip(text, max_chars)


def _arxiv_id(url: str) -> str:
    m = re.search(r"arxiv\.org/(?:abs|pdf|html)/([^/?#]+)", url or "")
    if not m:
        return ""
    ident = m.group(1)
    ident = re.sub(r"\.pdf$", "", ident)
    # Strip trailing version only for the modern numeric id form.
    ident = re.sub(r"(?<=\d)v\d+$", "", ident)
    return ident


def _biorxiv_pdf_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    path = parts.path.rstrip("/")
    if path.endswith(".pdf"):
        pdf_path = path
    elif path.endswith(".full"):
        pdf_path = path[:-5] + ".full.pdf"
    else:
        pdf_path = path + ".full.pdf"
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, pdf_path, "", ""))


def _doi_from_url(url: str) -> str:
    m = re.search(r"doi\.org/(10\.[^/?#]+/.+)$", url or "")
    return urllib.parse.unquote(m.group(1)) if m else ""


def _europepmc_lookup_doi(doi: str, timeout: float, ua: str) -> str:
    params = urllib.parse.urlencode({
        "query": f'DOI:"{doi}"',
        "format": "json",
        "resultType": "core",
        "pageSize": "1",
    })
    raw, _ = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + params, timeout, ua)
    doc = json.loads(raw.decode("utf-8", "replace"))
    results = ((doc.get("resultList") or {}).get("result") or [])
    return str(results[0].get("pmcid") or "") if results else ""


def fetch_full_text(item: dict[str, Any], settings: dict[str, Any], timeout: float = 20.0,
                    ua: str = DEFAULT_UA) -> dict[str, Any]:
    """Return {"text", "status", "source"} for one selected item."""
    max_chars = int(settings.get("fulltext_max_chars") or 18000)
    url = str(item.get("url") or "")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    errors: list[str] = []

    def full(text: str, source: str) -> dict[str, Any]:
        return {"text": _clip(text, max_chars), "status": "full", "source": source, "errors": []}

    if host.endswith("arxiv.org") or host.endswith("ar5iv.labs.arxiv.org"):
        ident = _arxiv_id(url)
        if ident:
            for candidate in (f"https://arxiv.org/html/{ident}", f"https://ar5iv.labs.arxiv.org/html/{ident}"):
                try:
                    raw, _ct = _get(candidate, timeout, ua)
                    text = html_to_text(raw, max_chars)
                    if len(text) >= 800:
                        return full(text, "arxiv_html")
                except Exception as exc:
                    errors.append(f"arxiv_html: {type(exc).__name__}: {exc}")

    if host.endswith("biorxiv.org") or host.endswith("medrxiv.org"):
        pdf_url = _biorxiv_pdf_url(url)
        try:
            raw, ct = _get(pdf_url, max(timeout, 30.0), ua)
            if "pdf" in ct.lower() or raw[:4] == b"%PDF":
                text = pdf_to_text(raw, max_chars)
                if len(text) >= 800:
                    return full(text, "biorxiv_pdf")
            errors.append(f"biorxiv_pdf: not a usable PDF ({ct})")
        except Exception as exc:
            errors.append(f"biorxiv_pdf: {type(exc).__name__}: {exc}")

    doi = str(item.get("doi") or "") or _doi_from_url(url)
    pmcid = str(item.get("pmcid") or "")
    if doi or pmcid:
        try:
            if not pmcid and doi:
                pmcid = _europepmc_lookup_doi(doi, timeout, ua)
            if pmcid:
                raw, _ct = _get(
                    f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML",
                    timeout, ua,
                )
                text = _extract_xml_text(raw, max_chars)
                if len(text) >= 800:
                    return full(text, "europepmc_fulltext")
        except Exception as exc:
            errors.append(f"europepmc: {type(exc).__name__}: {exc}")

    if host and host not in SKIP_HOSTS:
        try:
            raw, ct = _get(url, timeout, ua)
            if "pdf" in ct.lower() or raw[:4] == b"%PDF":
                text = pdf_to_text(raw, max_chars)
                src = "html_pdf"
            else:
                text = html_to_text(raw, max_chars)
                src = "html"
            if len(text) >= 800:
                return full(text, src)
            errors.append(f"html: extracted only {len(text)} chars")
        except Exception as exc:
            errors.append(f"html: {type(exc).__name__}: {exc}")

    summary = str(item.get("summary_original") or item.get("summary_zh") or "")
    return {
        "text": _clip(summary, max_chars),
        "status": "abstract",
        "source": "summary",
        "errors": errors,
    }


def fetch_full_texts(items: list[dict[str, Any]], settings: dict[str, Any],
                     timeout: float = 20.0, ua: str = DEFAULT_UA) -> dict[str, dict[str, Any]]:
    """Fetch full text for selected items; keyed by item id. Never raises."""
    results: dict[str, dict[str, Any]] = {}
    for item in items:
        iid = str(item.get("id") or "")
        if not iid:
            continue
        try:
            res = fetch_full_text(item, settings, timeout=timeout, ua=ua)
        except Exception as exc:  # defensive
            LOG.warning("fulltext failed for %s: %s", iid, exc)
            res = {
                "text": _clip(str(item.get("summary_original") or ""), int(settings.get("fulltext_max_chars") or 18000)),
                "status": "abstract",
                "source": "summary",
                "errors": [f"{type(exc).__name__}: {exc}"],
            }
        results[iid] = res
        LOG.info("fulltext %s: %s (%s, %d chars) %s", iid, res.get("status"), res.get("source"),
                 len(res.get("text") or ""), "; ".join(res.get("errors") or [])[:200])
    return results
