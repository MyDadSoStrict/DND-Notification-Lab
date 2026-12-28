#!/usr/bin/env python3
"""Optional push channels (Bark / ntfy / Telegram).

Nothing is sent unless the matching environment variables are configured.
Without credentials this module only prints a dry-run preview.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

from collector import iso

LOG = logging.getLogger("aihot.notifier")


class Notifier:
    def __init__(self, settings: dict[str, Any] | None = None,
                 env: dict[str, str] | None = None,
                 logger: logging.Logger = LOG):
        self.settings = settings or {}
        self.env = dict(os.environ) if env is None else env
        self.logger = logger

    def configured_channels(self) -> list[str]:
        channels: list[str] = []
        if (self.env.get("BARK_URL") or "").strip():
            channels.append("bark")
        if (self.env.get("NTFY_TOPIC") or "").strip():
            channels.append("ntfy")
        if (self.env.get("TELEGRAM_BOT_TOKEN") or "").strip() and (self.env.get("TELEGRAM_CHAT_ID") or "").strip():
            channels.append("telegram")
        return channels

    def _post(self, url: str, data: bytes, headers: dict[str, str], timeout: float = 10.0) -> None:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read(4096)

    def _send_bark(self, item: dict[str, Any]) -> None:
        url = (self.env.get("BARK_URL") or "").strip()
        if not url:
            raise RuntimeError("BARK_URL is empty")
        payload = {
            "title": item.get("push_title") or item.get("title_zh") or "资讯",
            "body": item.get("push_body") or item.get("summary_zh") or "",
            "url": item.get("url") or "",
            "group": "aihot-feed",
        }
        self._post(
            url,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

    def _send_ntfy(self, item: dict[str, Any]) -> None:
        topic = (self.env.get("NTFY_TOPIC") or "").strip()
        base = (self.env.get("NTFY_URL") or "https://ntfy.sh").strip().rstrip("/")
        if not topic:
            raise RuntimeError("NTFY_TOPIC is empty")
        title = item.get("push_title") or item.get("title_zh") or "资讯"
        body = item.get("push_body") or item.get("summary_zh") or ""
        # ntfy header values must be ASCII/latin-1 safe; fall back to transliterated title if needed.
        try:
            title.encode("latin-1")
        except UnicodeEncodeError:
            title = "AIHOT Feed"
        headers = {
            "Title": title,
            "Click": item.get("url") or "",
            "Tags": "brain",
            "Priority": "default",
        }
        self._post(f"{base}/{urllib.parse.quote(topic)}", body.encode("utf-8"), headers)

    def _send_telegram(self, item: dict[str, Any]) -> None:
        token = (self.env.get("TELEGRAM_BOT_TOKEN") or "").strip()
        chat_id = (self.env.get("TELEGRAM_CHAT_ID") or "").strip()
        if not token or not chat_id:
            raise RuntimeError("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing")
        text = "\n".join([
            str(item.get("push_title") or item.get("title_zh") or ""),
            str(item.get("push_body") or item.get("summary_zh") or ""),
            str(item.get("url") or ""),
        ]).strip()
        data = urllib.parse.urlencode({
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        }).encode("utf-8")
        self._post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data,
            {"Content-Type": "application/x-www-form-urlencoded"},
        )

    def _send(self, channel: str, item: dict[str, Any]) -> None:
        if channel == "bark":
            self._send_bark(item)
        elif channel == "ntfy":
            self._send_ntfy(item)
        elif channel == "telegram":
            self._send_telegram(item)
        else:
            raise ValueError(f"unknown channel: {channel}")

    def notify(self, items: list[dict[str, Any]], state: dict[str, Any], now: datetime) -> dict[str, Any]:
        """Push high-score, not-yet-pushed items. Returns a small result dict."""
        threshold = float(self.env.get("PUSH_MIN_SCORE") or self.settings.get("score_push", 9.0))
        limit = max(1, int(self.settings.get("notify_max_per_run") or 3))
        pushed = state.setdefault("pushed", {})
        candidates = [
            it for it in items
            if float(it.get("score") or 0) >= threshold and it.get("hash") not in pushed
        ]
        candidates.sort(key=lambda it: (-float(it.get("score") or 0), it.get("published_at") or ""))
        candidates = candidates[:limit]
        previews = [
            {
                "id": it.get("id"),
                "score": it.get("score"),
                "title": it.get("push_title") or it.get("title_zh"),
                "body": it.get("push_body") or it.get("summary_zh"),
                "url": it.get("url"),
            }
            for it in candidates
        ]
        channels = self.configured_channels()
        if not channels:
            for preview in previews:
                self.logger.info(
                    "[dry-run] push preview | %s | %s | %s",
                    preview.get("title"), preview.get("body"), preview.get("url"),
                )
            return {
                "enabled": True,
                "dry_run": True,
                "channels": [],
                "candidates": len(candidates),
                "sent": 0,
                "errors": [],
                "previews": previews,
            }

        sent = 0
        errors: list[str] = []
        for item in candidates:
            ok_any = False
            for channel in channels:
                try:
                    self._send(channel, item)
                    sent += 1
                    ok_any = True
                except Exception as exc:  # one broken channel must not stop the others
                    msg = f"{channel}: {type(exc).__name__}: {exc}"
                    errors.append(msg)
                    self.logger.warning("push via %s failed: %s", channel, exc)
            if ok_any:
                pushed[str(item.get("hash"))] = iso(now)
        return {
            "enabled": True,
            "dry_run": False,
            "channels": channels,
            "candidates": len(candidates),
            "sent": sent,
            "errors": errors,
            "previews": previews,
        }
