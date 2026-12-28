#!/usr/bin/env python3
"""Relevance prefilter, LLM scoring and rule-based offline fallback.

The LLM path is OpenAI-compatible and calls ``/chat/completions`` directly with
urllib, so no third-party SDK is required.  If DEEPSEEK_API_KEY is absent (or
the call fails), the same output schema is produced by deterministic rules.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector import iso, parse_datetime, slugify, tier_rank

LOG = logging.getLogger("aihot.scorer")
LAST_LLM_ERRORS: list[str] = []
LAST_OVERVIEW_ERRORS: list[str] = []
OVERVIEW_VERSION = 2

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "score_items.md"
OVERVIEW_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "overview_items.md"

ALLOWED_CATEGORIES = {"sleep_anesthesia", "ai_neuro", "both"}
ALLOWED_ITEM_TYPES = {"paper", "preprint", "tool", "news", "blog", "talk", "community"}

# ---------------------------------------------------------------------------
# keyword tables (label -> compiled regex).  Labels are reused as tags.
# ---------------------------------------------------------------------------

SLEEP_TERMS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pat, re.I)) for label, pat in [
        ("NREM", r"\bnrem\b|\bnon[\s-]*rem\b|\bslow[\s-]*wave sleep\b|\bslow oscillation"),
        ("REM睡眠", r"\brem[\s-]*sleep\b|\bparadoxical sleep\b|\brem\b"),
        ("睡眠", r"\bsleep\b|\bsleeping\b|\bsleepiness\b|\bhypersomn"),
        ("麻醉", r"\banesthesi\w*\b|\banaesthesi\w*\b|\banesthetic[s]?\b|\banaesthetic[s]?\b|\banalgesi\w*\b"),
        ("丙泊酚", r"\bpropofol\b"),
        ("氯胺酮", r"\bketamine\b|\besketamine\b"),
        ("吸入麻醉药", r"\bisoflurane\b|\bsevoflurane\b|\bdesflurane\b|\bhalothane\b|\bnitrous oxide\b"),
        ("右美托咪定", r"\bdexmedetomidine\b"),
        ("意识", r"\bconsciousness\b|\bconscious\b|\barousal\b|\bsedation\b|\banesthesia awareness\b"),
        ("食欲素", r"\borexin\b|\bhypocretin\b"),
        ("睡眠稳态", r"\bsleep homeostas\w*\b|\bsleep pressure\b|\bsleep deprivation\b|\bsleep rebound\b"),
        ("脑电/睡眠节律", r"\bsleep spindle[s]?\b|\bslow[\s-]*wave\b|\bdelta wave[s]?\b|\btheta oscillat\w*\b|\beeg\b|\belectroencephalog\w*\b"),
        ("睡眠环路", r"\bsuprachiasmatic\b|\bventrolateral preoptic\b|\bvlpo\b|\btuberomammillary\b|\bhistaminergic\b|\blocus coeruleus\b|\barousal circuit\w*\b"),
        ("昼夜节律", r"\bcircadian\b"),
    ]
]

NEURO_TERMS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pat, re.I)) for label, pat in [
        ("神经科学", r"\bneuroscience\b|\bneurobiology\b|\bneurobiological\b"),
        ("神经元", r"\bneurons?\b|\bneuronal\b|\bneural progenitor"),
        ("神经环路", r"\bneural circuit[s]?\b|\bcircuit[s]?\b|\bconnectiv\w*\b|\bprojection[s]? neuron"),
        ("突触", r"\bsynap(?:se|ses|tic|tically)\b|\bneurotransmitter[s]?\b|\breceptor[s]?\b"),
        ("脑区", r"\bbrain\b|\bcortex\b|\bcortical\b|\bhippocamp\w*\b|\bthalam\w*\b|\bamygdal\w*\b|\bstriat\w*\b|\bcerebell\w*\b|\bhypothalam\w*\b|\bbrainstem\b|\bprefrontal\b"),
        ("电生理", r"\belectrophysiolog\w*\b|\bpatch[\s-]*clamp\b|\bsingle[\s-]*unit\b|\bspike sorting\b|\bspike train[s]?\b|\bneuropixels\b|\blocal field potential[s]?\b|\blfp\b"),
        ("钙成像", r"\bcalcium imaging\b|\btwo[\s-]*photon\b|\bvoltage imaging\b|\bminiscope\b|\bgenetically encoded (calcium )?indicator"),
        ("脑成像/脑电", r"\beeg\b|\bmeg\b|\bfmri\b|\bneuroimaging\b|\bemg\b"),
        ("连接组", r"\bconnectom\w*\b|\bbrain atlas\b|\bneural atlas\b"),
        ("神经数据", r"\bneural data\b|\bneural population\b|\bneural activity\b|\bneural recording[s]?\b|\bspike data\b|\bneurodata\b|\bneuroinformatics\b"),
        ("脑机接口", r"\bbci\b|\bbrain[\s-]*computer interface\b|\bbrain[\s-]*machine interface\b|\bneural interface\b|\bneuralink\b|\bimplantable electrode"),
        ("神经编解码", r"\bneural decod\w*\b|\bneural encod\w*\b|\bbrain decod\w*\b|\bdecod\w* (?:neural|brain|eeg|spikes?|population activity)\b|\bencod\w* (?:neural|brain|eeg|spikes?|population activity)\b"),
        ("计算神经科学", r"\bcomputational neuroscience\b|\bneuroai\b|\bai for neuroscience\b"),
        ("神经基础模型", r"\bbrain foundation model[s]?\b|\bneural foundation model[s]?\b|\bfoundation model[s]? for (?:the )?brain\b"),
        ("开源神经工具", r"\bdeeplabcut\b|\bsuite2p\b|\bsleap\b|\bspikeinterface\b|\bkilosort\b|\bcaiman\b|\bnapari\b"),
    ]
]

AI_TERMS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pat, re.I)) for label, pat in [
        ("人工智能", r"\bartificial intelligence\b|\bai\b"),
        ("机器学习", r"\bmachine learning\b|\bdeep learning\b|\bneural network[s]?\b|\btransformer[s]?\b|\bfoundation model[s]?\b|\bllm[s]?\b|\blarge language model[s]?\b|\bself[\s-]*supervised\b|\brepresentation learning\b"),
        ("解码/编码", r"\bdecoder[s]?\b|\bdecoding\b|\bencoder[s]?\b|\bencoding\b|\bdecod\w*\b|\bencod\w*\b"),
        ("基础模型", r"\bfoundation model[s]?\b|\blarge model[s]?\b|\bworld model[s]?\b"),
        ("神经AI", r"\bneuroai\b|\bai for neuroscience\b|\bcomputational neuroscience\b"),
    ]
]

STRONG_LABELS = {"脑机接口", "神经编解码", "连接组", "神经数据", "计算神经科学", "神经基础模型", "开源神经工具"}

NOISE_TERMS: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pat, re.I)) for label, pat in [
        ("mass_sleep_hygiene",
         r"\bsleep hygiene\b|\bhow to sleep better\b|\bsleep better\b|\bsleep tips\b|\bimprove your sleep\b|\bbest mattress\b|\bpillow\b|\bsleep supplement[s]?\b|\bsleep aid[s]?\b|\bsleep gummies\b|\bmelatonin supplement[s]?\b|\bweighted blanket\b"),
        ("ad_marketing",
         r"\bsponsored\b|\badvertorial\b|\bpromo code\b|\bdiscount code\b|\bgiveaway\b|\bblack friday\b|\bcyber monday\b|\baffiliate\b"),
        ("commercial_course",
         r"\bonline course\b|\bcourse registration\b|\bbootcamp\b|\bcertification course\b"),
        ("clinical_no_mechanism",
         r"\bnursing\b[^.]{0,80}\b(protocol|guideline|care|education|intervention|management)\b|\b(protocol|guideline|care|education|intervention|management)\b[^.]{0,80}\bnursing\b|\bpatient education\b|\bclinical practice guideline\b|\bpostoperative nursing\b|\bicu nursing\b|\bhospital policy\b"),
        ("ai_marketing",
         r"\b(revolutionary|game[- ]changing)\s+ai\b|\bai\s+(will\s+)?revolutioni[sz]e\b|\bunlock the power of ai\b"),
    ]
]

TITLE_PRIORITY_SLEEP = [
    "食欲素", "NREM", "REM睡眠", "麻醉", "丙泊酚", "氯胺酮", "吸入麻醉药",
    "右美托咪定", "意识", "睡眠稳态", "脑电/睡眠节律", "睡眠环路", "昼夜节律", "睡眠",
]
TITLE_PRIORITY_AI = [
    "脑机接口", "神经基础模型", "计算神经科学", "神经AI", "连接组", "神经编解码",
    "钙成像", "电生理", "脑成像/脑电", "神经环路", "神经元", "突触", "脑区",
    "神经数据", "开源神经工具", "神经科学", "机器学习", "基础模型", "人工智能", "解码/编码",
]
TYPE_LABEL_ZH = {
    "paper": "论文", "preprint": "预印本", "tool": "开源工具", "news": "新闻",
    "blog": "博客", "talk": "讲座", "community": "社区讨论",
}
TIER_BONUS = {"T1": 0.8, "T1.5": 0.5, "T1_5": 0.5, "T2": 0.3}
TYPE_BONUS = {
    "paper": 0.6, "preprint": 0.6, "tool": 0.7, "news": 0.5,
    "blog": 0.5, "talk": 0.4, "community": 0.4,
}


def clip(text: str, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(s) <= limit:
        return s
    return (s[: max(0, limit - 1)].rstrip() + "…") if limit > 0 else ""


def _match_terms(text: str, table: list[tuple[str, re.Pattern[str]]]) -> list[str]:
    return [label for label, rx in table if rx.search(text)]


def _item_text(item: dict[str, Any]) -> str:
    return " ".join([
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
    ])


def analyze_item(item: dict[str, Any]) -> dict[str, Any]:
    text = _item_text(item)
    sleep = _match_terms(text, SLEEP_TERMS)
    neuro = _match_terms(text, NEURO_TERMS)
    ai = _match_terms(text, AI_TERMS)
    noise = _match_terms(text, NOISE_TERMS)
    strong = set(neuro) & STRONG_LABELS
    force = bool(item.get("force_include"))
    hint = item.get("category_hint")
    is_ai_neuro = bool((neuro and ai) or strong or (force and hint in ("ai_neuro", "both")))
    is_sleep = bool(sleep)
    if force and not (is_sleep or is_ai_neuro):
        is_sleep = hint in ("sleep_anesthesia", "both")
        is_ai_neuro = hint in ("ai_neuro", "both")
    if is_sleep and is_ai_neuro:
        category = "both"
    elif is_sleep:
        category = "sleep_anesthesia"
    elif is_ai_neuro:
        category = "ai_neuro"
    else:
        category = None
    return {
        "sleep": sleep,
        "neuro": neuro,
        "ai": ai,
        "noise": noise,
        "strong": sorted(strong),
        "is_sleep": is_sleep,
        "is_ai_neuro": is_ai_neuro,
        "category": category,
        "force_include": force,
    }


def gate_item(item: dict[str, Any], analysis: dict[str, Any]) -> tuple[bool, str]:
    """Return (passes_coarse_filter, drop_reason)."""
    if analysis["noise"]:
        return False, analysis["noise"][0]
    if not (analysis["is_sleep"] or analysis["is_ai_neuro"]):
        return False, "no_domain_match"
    return True, ""


def _infer_item_type(item: dict[str, Any]) -> str:
    hint = item.get("item_type_hint")
    if hint in ALLOWED_ITEM_TYPES:
        return str(hint)
    sid = str(item.get("source_id") or "")
    kind = item.get("source_kind")
    if kind == "hn_algolia" or sid.startswith("reddit") or sid.startswith("bluesky"):
        return "community"
    if "arxiv" in sid or "biorxiv" in sid:
        return "preprint"
    if "europepmc" in sid:
        return "paper"
    if "releases" in sid:
        return "tool"
    return "news"


def _rule_title_zh(item: dict[str, Any], analysis: dict[str, Any], item_type: str) -> str:
    sleep_hits = analysis["sleep"]
    neuro_hits = analysis["neuro"]
    ai_hits = analysis["ai"]
    all_hits = list(dict.fromkeys(sleep_hits + neuro_hits + ai_hits))
    if item_type == "tool":
        name = str(item.get("source_name") or "神经工具").replace(" Releases", "").replace(" releases", "")
        core = f"{name} 发布新版本"
    elif analysis["category"] == "both":
        s0 = next((x for x in TITLE_PRIORITY_SLEEP if x in sleep_hits), "睡眠")
        a0 = next((x for x in TITLE_PRIORITY_AI if x in (ai_hits + neuro_hits)), "神经AI")
        core = f"AI解码{s0}：{a0}"
    elif analysis["category"] == "sleep_anesthesia":
        picked = [x for x in TITLE_PRIORITY_SLEEP if x in sleep_hits][:2]
        if len(picked) >= 2:
            core = f"{picked[0]}与{picked[1]}"
        elif picked:
            core = f"{picked[0]}神经机制"
        else:
            core = "睡眠与麻醉机制"
    else:
        picked = [x for x in TITLE_PRIORITY_AI if x in (ai_hits + neuro_hits)][:2]
        if "脑机接口" in all_hits:
            core = "脑机接口新进展"
        elif "神经基础模型" in all_hits:
            core = "神经基础模型进展"
        elif "神经编解码" in all_hits:
            core = "神经编解码进展"
        elif len(picked) >= 2:
            core = f"{picked[0]}×{picked[1]}"
        elif picked:
            core = f"{picked[0]}新进展"
        else:
            core = "AI+神经新进展"
    return clip("【离线】" + core, 28)


def _rule_tags(item: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    labels = list(dict.fromkeys(analysis["sleep"] + analysis["neuro"] + analysis["ai"]))
    # Prefer the most specific labels first.
    order = TITLE_PRIORITY_SLEEP + TITLE_PRIORITY_AI
    labels.sort(key=lambda x: order.index(x) if x in order else 99)
    tags = labels[:5]
    if not tags:
        tags = list(dict.fromkeys(item.get("source_tags") or []))[:5]
    if len(tags) < 2:
        tags += [t for t in (item.get("source_tags") or []) if t not in tags][: 5 - len(tags)]
    return tags[:5]


def _rule_why(category: str) -> str:
    if category == "both":
        return "同时涉及睡眠或麻醉神经机制与 AI+神经方法，可作为交叉方向的线索。"
    if category == "sleep_anesthesia":
        return "涉及睡眠或麻醉的神经机制/研究技术，值得追踪后续证据。"
    return "属于 AI+神经方向的研究、工具或社区动态，值得关注其方法或可用性。"


def rule_score(item: dict[str, Any], analysis: dict[str, Any], now: datetime,
               settings: dict[str, Any]) -> dict[str, Any]:
    item_type = _infer_item_type(item)
    category = analysis["category"] or str(item.get("category_hint") or "ai_neuro")
    if category not in ALLOWED_CATEGORIES:
        category = "ai_neuro"
    pass_gate, gate_reason = gate_item(item, analysis)

    all_hits = set(analysis["sleep"] + analysis["neuro"] + analysis["ai"])
    score = 2.8
    score += min(2.0, 0.45 * len(analysis["sleep"]))
    score += min(1.5, 0.35 * len(analysis["neuro"]))
    score += min(1.5, 0.35 * len(analysis["ai"]))
    score += min(1.2, 0.25 * len(all_hits))
    score += TIER_BONUS.get(str(item.get("source_tier") or "T2"), 0.3)
    score += TYPE_BONUS.get(item_type, 0.4)

    pub = parse_datetime(item.get("published_at"))
    if pub is not None:
        days = max(0.0, (now - pub).total_seconds() / 86400.0)
        if days <= 1.0:
            score += 0.5
        elif days <= 2.0:
            score += 0.3
        elif days <= 3.0:
            score += 0.1
    summary_len = len(str(item.get("summary") or ""))
    if summary_len > 150:
        score += 0.4
    if summary_len > 400:
        score += 0.2
    if category == "both":
        score += 0.3
    if analysis["force_include"]:
        score += 2.0
    if analysis["noise"]:
        score -= 4.5
    score = max(0.0, min(10.0, round(score, 1)))
    impact_score = _rule_impact(item, analysis, score)

    relevant = bool(pass_gate)
    if not pass_gate:
        drop_reason = gate_reason
    elif score < float(settings.get("score_select", 7.0)):
        drop_reason = "low_score"
    else:
        drop_reason = ""

    title_zh = _rule_title_zh(item, analysis, item_type)
    tags = _rule_tags(item, analysis)
    why = _rule_why(category)
    date_part = (item.get("published_at") or "")[:10]
    summary_zh = (
        f"来源：{item.get('source_name') or '未知来源'}，{date_part}。"
        f"原标题：{clip(str(item.get('title') or ''), 90)}。"
        f"规则命中：{'、'.join(tags) if tags else '来源主题'}；未调用大模型，以上为占位摘要。"
    )
    return {
        "relevant": relevant,
        "score": score,
        "impact_score": impact_score,
        "impact_reason": "离线规则估算（未调用大模型）。",
        "category": category,
        "item_type": item_type,
        "title_zh": title_zh,
        "summary_zh": clip(summary_zh, 240),
        "why_it_matters": clip(why, 60),
        "push_title": clip(title_zh, 16),
        "push_body": clip(why, 48),
        "tags": tags,
        "cluster_key": slugify(str(item.get("title") or "")) or str(item.get("id") or "item"),
        "drop_reason": drop_reason,
        "scoring": "rule",
        "matched_terms": sorted(all_hits),
    }


def _rule_impact(item: dict[str, Any], analysis: dict[str, Any], score: float) -> float:
    """Offline fallback estimate of the academic-impact axis (0-10)."""
    item_type = _infer_item_type(item)
    impact = 3.2
    if item_type in ("paper", "preprint"):
        impact += 1.1
    elif item_type == "tool":
        impact += 1.3
    elif item_type in ("news", "blog"):
        impact += 0.4
    impact += TIER_BONUS.get(str(item.get("source_tier") or "T2"), 0.3)
    all_hits = set(analysis["sleep"] + analysis["neuro"] + analysis["ai"])
    impact += min(1.2, 0.2 * len(all_hits))
    text = _item_text(item).lower()
    signals = (
        "novel", "new mechanism", "first", "reveals", "identifies", "causes",
        "drives", "foundation model", "enables", "paradigm", "breakthrough",
        "optogenetic", "chemogenetic", "connectome",
    )
    impact += min(1.2, 0.3 * sum(1 for s in signals if s in text))
    if re.search(r"\b(mice|mouse|rats?|humans?|patients?|clinical|disease|disorder)\b", text, re.I):
        impact += 0.4
    source_name = str(item.get("source_name") or "").lower()
    if any(k in source_name for k in ("nature", "science", "cell", "mit", "stanford", "allen")):
        impact += 0.4
    return max(0.0, min(10.0, round(impact, 1)))


# ---------------------------------------------------------------------------
# LLM path
# ---------------------------------------------------------------------------

PROMPT_CACHE: str | None = None
OVERVIEW_PROMPT_CACHE: str | None = None


def _system_prompt() -> str:
    global PROMPT_CACHE
    if PROMPT_CACHE is None:
        PROMPT_CACHE = PROMPT_PATH.read_text(encoding="utf-8")
    return PROMPT_CACHE


def _overview_system_prompt() -> str:
    global OVERVIEW_PROMPT_CACHE
    if OVERVIEW_PROMPT_CACHE is None:
        OVERVIEW_PROMPT_CACHE = OVERVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    return OVERVIEW_PROMPT_CACHE


def llm_model_name(settings: dict[str, Any]) -> str:
    return (os.environ.get("LLM_MODEL") or os.environ.get("DEEPSEEK_MODEL")
            or str(settings.get("llm_model") or "deepseek-flash"))


def llm_base_url(settings: dict[str, Any]) -> str:
    return (os.environ.get("LLM_BASE_URL") or os.environ.get("DEEPSEEK_BASE_URL")
            or str(settings.get("llm_base_url") or "https://api.deepseek.com/v1")).rstrip("/")


def _extract_json(content: str) -> Any:
    s = (content or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError as exc:
        start, end = s.find("{"), s.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(s[start:end + 1])
            except json.JSONDecodeError as inner:
                raise ValueError(f"LLM content is not valid JSON: {s[:200]!r}") from inner
        raise ValueError(f"LLM content is not JSON: {s[:200]!r}") from exc


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _call_llm(batch: list[dict[str, Any]], settings: dict[str, Any], api_key: str) -> list[dict[str, Any]]:
    model = llm_model_name(settings)
    base = llm_base_url(settings)
    timeout = float(os.environ.get("LLM_TIMEOUT") or settings.get("llm_timeout") or 45)
    user_items = []
    for item in batch:
        user_items.append({
            "id": item.get("id"),
            "title": item.get("title"),
            "url": item.get("url"),
            "source": item.get("source_name"),
            "source_kind": item.get("source_kind"),
            "published_at": item.get("published_at"),
            "item_type_hint": item.get("item_type_hint"),
            "snippet": clip(str(item.get("summary") or ""), 700),
        })
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": json.dumps({"items": user_items}, ensure_ascii=False)},
        ],
        "temperature": float(settings.get("llm_temperature", 0.2)),
        "max_tokens": int(settings.get("llm_max_tokens", 2600)),
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        body = _http_post_json(base + "/chat/completions", payload, headers, timeout)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            detail = ""
        if exc.code == 400:
            # Some OpenAI-compatible gateways reject response_format; retry once without it.
            payload.pop("response_format", None)
            try:
                body = _http_post_json(base + "/chat/completions", payload, headers, timeout)
            except urllib.error.HTTPError as exc2:
                try:
                    detail2 = exc2.read().decode("utf-8", "replace")[:300]
                except Exception:
                    detail2 = ""
                raise ValueError(f"LLM HTTP {exc2.code}: {detail2}") from exc2
        else:
            raise ValueError(f"LLM HTTP {exc.code}: {detail}") from exc
    if isinstance(body, dict) and body.get("error"):
        raise ValueError(f"LLM API error: {str(body.get('error'))[:300]}")
    choices = body.get("choices") if isinstance(body, dict) else None
    if not choices:
        raise ValueError(f"LLM response has no choices: {str(body)[:300]}")
    message = (choices[0] or {}).get("message") or {}
    content = message.get("content") or ""
    if not str(content).strip():
        raise ValueError(
            "LLM returned empty content; "
            f"finish_reason={(choices[0] or {}).get('finish_reason')!r}; "
            f"message_keys={sorted(message.keys())}"
        )
    parsed = _extract_json(content)
    if isinstance(parsed, dict):
        items = parsed.get("items")
    else:
        items = parsed
    if not isinstance(items, list):
        raise ValueError("LLM response has no items array")
    return [x for x in items if isinstance(x, dict)]


def _call_overview_llm(batch: list[dict[str, Any]], settings: dict[str, Any], api_key: str,
                       full_text_map: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Second-stage LLM call: only for selected items, producing a deeper overview."""
    model = llm_model_name(settings)
    base = llm_base_url(settings)
    timeout = float(os.environ.get("LLM_TIMEOUT") or settings.get("llm_timeout") or 45)
    user_items = []
    for item in batch:
        ft = (full_text_map or {}).get(str(item.get("id"))) or {}
        excerpt = ft.get("text") or item.get("summary_original") or ""
        user_items.append({
            "id": item.get("id"),
            "title": item.get("title"),
            "title_zh": item.get("title_zh"),
            "source": (item.get("source") or {}).get("name") or item.get("source_name"),
            "published_at": item.get("published_at"),
            "item_type": item.get("item_type"),
            "impact_score": item.get("impact_score"),
            "impact_reason": item.get("impact_reason"),
            "summary_zh": item.get("summary_zh"),
            "why_it_matters": item.get("why_it_matters"),
            "tags": item.get("tags") or [],
            "full_text_status": ft.get("status") or item.get("full_text_status") or "abstract",
            "source_excerpt": clip(str(excerpt), int(settings.get("fulltext_max_chars") or 18000)),
        })
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _overview_system_prompt()},
            {"role": "user", "content": json.dumps({"items": user_items}, ensure_ascii=False)},
        ],
        "temperature": float(settings.get("llm_temperature", 0.2)),
        "max_tokens": int(settings.get("overview_max_tokens") or settings.get("llm_max_tokens") or 8192),
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        body = _http_post_json(base + "/chat/completions", payload, headers, timeout)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            detail = ""
        if exc.code == 400:
            payload.pop("response_format", None)
            try:
                body = _http_post_json(base + "/chat/completions", payload, headers, timeout)
            except urllib.error.HTTPError as exc2:
                try:
                    detail2 = exc2.read().decode("utf-8", "replace")[:300]
                except Exception:
                    detail2 = ""
                raise ValueError(f"LLM overview HTTP {exc2.code}: {detail2}") from exc2
        else:
            raise ValueError(f"LLM overview HTTP {exc.code}: {detail}") from exc
    if isinstance(body, dict) and body.get("error"):
        raise ValueError(f"LLM overview API error: {str(body.get('error'))[:300]}")
    choices = body.get("choices") if isinstance(body, dict) else None
    if not choices:
        raise ValueError(f"LLM overview response has no choices: {str(body)[:300]}")
    message = (choices[0] or {}).get("message") or {}
    content = message.get("content") or ""
    if not str(content).strip():
        raise ValueError(
            "LLM overview returned empty content; "
            f"finish_reason={(choices[0] or {}).get('finish_reason')!r}; "
            f"message_keys={sorted(message.keys())}"
        )
    parsed = _extract_json(content)
    items = parsed.get("items") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        raise ValueError("LLM overview response has no items array")
    return [x for x in items if isinstance(x, dict)]


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("true", "yes", "1", "y")


def _as_score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    if score != score:  # NaN
        return 0.0
    return max(0.0, min(10.0, round(score, 1)))


def normalize_llm_result(raw: dict[str, Any], item: dict[str, Any], analysis: dict[str, Any],
                         settings: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    fallback = rule_score(
        item, analysis,
        now or parse_datetime(item.get("fetched_at")) or datetime.now(timezone.utc),
        settings,
    )
    relevant = _as_bool(raw.get("relevant"))
    score = _as_score(raw.get("score"))
    impact_score = _as_score(raw.get("impact_score"))
    impact_reason = clip(str(raw.get("impact_reason") or ""), 60)
    if score >= 9.0 and impact_score < 8.0:
        score = 8.0
    if not impact_reason:
        impact_reason = fallback.get("impact_reason", "")
    category = raw.get("category") if raw.get("category") in ALLOWED_CATEGORIES else fallback["category"]
    item_type = raw.get("item_type") if raw.get("item_type") in ALLOWED_ITEM_TYPES else fallback["item_type"]
    title_zh = clip(str(raw.get("title_zh") or ""), 28) or fallback["title_zh"]
    summary_zh = clip(str(raw.get("summary_zh") or ""), 240) or fallback["summary_zh"]
    why = clip(str(raw.get("why_it_matters") or ""), 60) or fallback["why_it_matters"]
    push_title = clip(str(raw.get("push_title") or ""), 16) or clip(title_zh, 16)
    push_body = clip(str(raw.get("push_body") or ""), 48) or clip(why, 48)
    tags_raw = raw.get("tags")
    if isinstance(tags_raw, list):
        tags = [clip(str(t), 24) for t in tags_raw if str(t).strip()][:5]
    elif isinstance(tags_raw, str):
        tags = [clip(t, 24) for t in re.split(r"[,，、;；]", tags_raw) if t.strip()][:5]
    else:
        tags = []
    if not tags:
        tags = fallback["tags"]
    cluster_key = slugify(str(raw.get("cluster_key") or "")) or fallback["cluster_key"]
    drop_reason = clip(str(raw.get("drop_reason") or ""), 60)
    if not relevant:
        drop_reason = drop_reason or "not_relevant"
    elif score < float(settings.get("score_select", 7.0)):
        drop_reason = drop_reason or "low_score"
    else:
        drop_reason = ""
    return {
        "relevant": relevant,
        "score": score,
        "impact_score": impact_score,
        "impact_reason": impact_reason,
        "category": category,
        "item_type": item_type,
        "title_zh": title_zh,
        "summary_zh": summary_zh,
        "why_it_matters": why,
        "push_title": push_title,
        "push_body": push_body,
        "tags": tags,
        "cluster_key": cluster_key,
        "drop_reason": drop_reason,
        "scoring": "llm",
        "scorer_model": llm_model_name(settings),
        "matched_terms": sorted(set(analysis["sleep"] + analysis["neuro"] + analysis["ai"])),
    }


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def _merge_feed_item(item: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("id"),
        "hash": item.get("hash"),
        "title": item.get("title"),
        "title_zh": payload.get("title_zh"),
        "url": item.get("url"),
        "published_at": item.get("published_at"),
        "fetched_at": item.get("fetched_at"),
        "date_inferred": bool(item.get("date_inferred")),
        "source": {
            "id": item.get("source_id"),
            "name": item.get("source_name"),
            "kind": item.get("source_kind"),
            "tier": item.get("source_tier"),
            "homepage": item.get("source_homepage") or "",
        },
        "summary_original": item.get("summary") or "",
        "summary_zh": payload.get("summary_zh"),
        "why_it_matters": payload.get("why_it_matters"),
        "push_title": payload.get("push_title"),
        "push_body": payload.get("push_body"),
        "category": payload.get("category"),
        "item_type": payload.get("item_type"),
        "score": payload.get("score"),
        "impact_score": payload.get("impact_score"),
        "impact_reason": payload.get("impact_reason") or "",
        "relevant": bool(payload.get("relevant")),
        "tags": payload.get("tags") or [],
        "cluster_key": payload.get("cluster_key") or "",
        "drop_reason": payload.get("drop_reason") or "",
        "scoring": payload.get("scoring") or "rule",
        "scorer_model": payload.get("scorer_model") or "",
        "matched_terms": payload.get("matched_terms") or [],
        "overview_zh": payload.get("overview_zh") or "",
        "key_points": payload.get("key_points") or [],
        "caveat_zh": payload.get("caveat_zh") or "",
        "overview_scoring": payload.get("overview_scoring") or "",
        "overview_model": payload.get("overview_model") or "",
        "overview_version": int(payload.get("overview_version") or 0),
        "full_text_status": payload.get("full_text_status") or "abstract",
        "full_text_source": payload.get("full_text_source") or "summary",
        "full_text_chars": int(payload.get("full_text_chars") or 0),
    }


def score_items(items: list[dict[str, Any]], *, settings: dict[str, Any], now: datetime,
                force_rule: bool = False, logger: logging.Logger = LOG) -> list[dict[str, Any]]:
    """Return scored feed items (both selected and dropped), same order as input."""
    global LAST_LLM_ERRORS
    LAST_LLM_ERRORS = []
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    use_llm = bool(api_key) and not force_rule
    analyses = [analyze_item(it) for it in items]
    gates = [gate_item(it, an) for it, an in zip(items, analyses)]
    results: dict[str, dict[str, Any]] = {}

    if use_llm:
        candidates = [(it, an) for it, an, (ok, _) in zip(items, analyses, gates) if ok]
        max_llm = int(settings.get("max_llm_items") or 48)
        candidates = candidates[: max(0, max_llm)]
        batch_size = max(1, int(settings.get("llm_batch_size") or 8))
        total_batches = (len(candidates) + batch_size - 1) // batch_size
        for b in range(total_batches):
            batch = candidates[b * batch_size:(b + 1) * batch_size]
            batch_items = [x[0] for x in batch]
            try:
                raw_items = _call_llm(batch_items, settings, api_key)
                by_id = {str(x.get("id")): x for x in raw_items}
                missing = [(it, an) for it, an in batch if str(it.get("id")) not in by_id]
                if 0 < len(missing) < len(batch_items):
                    logger.info("LLM omitted %d/%d item(s) in batch %d/%d; retrying them once",
                                len(missing), len(batch_items), b + 1, total_batches)
                    try:
                        extra_items = _call_llm([x[0] for x in missing], settings, api_key)
                        for extra in extra_items:
                            by_id.setdefault(str(extra.get("id")), extra)
                    except Exception as exc_retry:
                        logger.warning("retry for omitted items failed: %s", exc_retry)
                        LAST_LLM_ERRORS.append(f"omitted retry {b + 1}/{total_batches}: {exc_retry}")
                logger.info("LLM batch %d/%d: %d items -> %d results", b + 1, total_batches,
                            len(batch_items), len(by_id))
                for it, an in batch:
                    raw = by_id.get(str(it.get("id")))
                    if raw is None:
                        payload = rule_score(it, an, now, settings)
                    else:
                        payload = normalize_llm_result(raw, it, an, settings, now)
                    results[str(it.get("id"))] = _merge_feed_item(it, payload)
            except Exception as exc:
                logger.warning("LLM batch %d/%d failed, falling back to rules: %s", b + 1, total_batches, exc)
                LAST_LLM_ERRORS.append(f"batch {b + 1}/{total_batches}: {exc}")
                for it, an in batch:
                    results[str(it.get("id"))] = _merge_feed_item(it, rule_score(it, an, now, settings))

    output: list[dict[str, Any]] = []
    for it, an, (ok, _reason) in zip(items, analyses, gates):
        iid = str(it.get("id"))
        if iid in results:
            output.append(results[iid])
            continue
        payload = rule_score(it, an, now, settings)
        if not ok:
            payload["relevant"] = False
            payload["drop_reason"] = payload.get("drop_reason") or _reason
        output.append(_merge_feed_item(it, payload))
    return output


def split_selected(items: list[dict[str, Any]], settings: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    threshold = float(settings.get("score_select", 7.0))
    selected, dropped = [], []
    for it in items:
        if it.get("relevant") and float(it.get("score") or 0) >= threshold:
            selected.append(it)
        else:
            dropped.append(it)
    return selected, dropped


def _fallback_overview(item: dict[str, Any]) -> dict[str, Any]:
    summary = str(item.get("summary_zh") or "").strip()
    why = str(item.get("why_it_matters") or "").strip()
    points = [clip(why, 48)] if why else []
    caveat = (
        "离线模式仅做摘要提取，未调用大模型生成深度速览。"
        if item.get("scoring") == "rule"
        else "深度速览暂不可用，请以原文为准。"
    )
    if not summary:
        summary = "暂无详细速览，请以原文为准。"
    return {
        "overview_zh": summary,
        "key_points": points,
        "caveat_zh": caveat,
        "overview_scoring": "rule",
        "overview_model": "",
        "overview_version": OVERVIEW_VERSION,
    }


def normalize_overview_result(raw: dict[str, Any], item: dict[str, Any],
                              settings: dict[str, Any]) -> dict[str, Any]:
    fallback = _fallback_overview(item)
    overview = clip(str(raw.get("overview_zh") or ""), 700)
    if not overview:
        return fallback
    points_raw = raw.get("key_points")
    if isinstance(points_raw, list):
        points = [clip(str(x), 70) for x in points_raw if str(x).strip()][:5]
    elif isinstance(points_raw, str):
        points = [clip(x, 70) for x in re.split(r"[,，、;；\n]", points_raw) if x.strip()][:5]
    else:
        points = []
    if not points:
        points = fallback["key_points"]
    return {
        "overview_zh": overview,
        "key_points": points,
        "caveat_zh": clip(str(raw.get("caveat_zh") or ""), 100),
        "overview_scoring": "llm",
        "overview_model": llm_model_name(settings),
        "overview_version": OVERVIEW_VERSION,
    }


def enrich_overviews(items: list[dict[str, Any]], *, settings: dict[str, Any], now: datetime,
                     force_rule: bool = False, logger: logging.Logger = LOG,
                     full_text_map: dict[str, dict[str, Any]] | None = None) -> None:
    """Second-stage writing for selected items only; mutates items in place.

    Items already enriched by the LLM are skipped. If the API key is absent or
    the call fails, a rule-based fallback from summary_zh keeps the app usable.
    """
    global LAST_OVERVIEW_ERRORS
    LAST_OVERVIEW_ERRORS = []
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    use_llm = bool(api_key) and not force_rule
    targets: list[dict[str, Any]] = []
    for item in items:
        has_overview = bool(str(item.get("overview_zh") or "").strip())
        version = int(item.get("overview_version") or 0)
        is_llm = item.get("overview_scoring") == "llm" and has_overview and version >= OVERVIEW_VERSION
        if is_llm:
            continue
        if use_llm:
            targets.append(item)
        elif not has_overview:
            item.update(_fallback_overview(item))
    for item in items:
        ft = (full_text_map or {}).get(str(item.get("id")))
        if ft:
            item["full_text_status"] = ft.get("status") or "abstract"
            item["full_text_source"] = ft.get("source") or "summary"
            item["full_text_chars"] = len(str(ft.get("text") or ""))
        else:
            item.setdefault("full_text_status", "abstract")
            item.setdefault("full_text_source", "summary")
            item.setdefault("full_text_chars", 0)

    if use_llm and targets:
        max_items = int(settings.get("overview_max_items") or 20)
        targets = targets[: max(0, max_items)]
        batch_size = max(1, int(settings.get("overview_batch_size") or 5))
        total_batches = (len(targets) + batch_size - 1) // batch_size
        for b in range(total_batches):
            batch = targets[b * batch_size:(b + 1) * batch_size]
            try:
                raw_items = _call_overview_llm(batch, settings, api_key, full_text_map)
                by_id = {str(x.get("id")): x for x in raw_items}
                missing = [it for it in batch if str(it.get("id")) not in by_id]
                if 0 < len(missing) < len(batch):
                    logger.info("Overview LLM omitted %d/%d item(s) in batch %d/%d; retrying them once",
                                len(missing), len(batch), b + 1, total_batches)
                    try:
                        extra = _call_overview_llm(missing, settings, api_key, full_text_map)
                        for x in extra:
                            by_id.setdefault(str(x.get("id")), x)
                    except Exception as exc_retry:
                        logger.warning("overview retry for omitted items failed: %s", exc_retry)
                        LAST_OVERVIEW_ERRORS.append(f"overview omitted retry {b + 1}/{total_batches}: {exc_retry}")
                logger.info("Overview LLM batch %d/%d: %d items -> %d results",
                            b + 1, total_batches, len(batch), len(by_id))
                for item in batch:
                    raw = by_id.get(str(item.get("id")))
                    if raw is None:
                        item.update(_fallback_overview(item))
                    else:
                        item.update(normalize_overview_result(raw, item, settings))
            except Exception as exc:
                logger.warning("Overview LLM batch %d/%d failed, falling back: %s", b + 1, total_batches, exc)
                LAST_OVERVIEW_ERRORS.append(f"overview batch {b + 1}/{total_batches}: {exc}")
                for item in batch:
                    item.update(_fallback_overview(item))

    for item in items:
        if not str(item.get("overview_zh") or "").strip():
            item.update(_fallback_overview(item))
