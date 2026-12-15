"""Minimal Telegram sender (Bot API over HTTPS). Sends to one or more chats."""
from __future__ import annotations

import asyncio
import logging

from .http import Http

log = logging.getLogger("telegram")


class Telegram:
    def __init__(self, http: Http, token: str, chat_ids: list[str], dry_run: bool = False):
        self.http = http
        self.token = token
        self.chat_ids = chat_ids
        self.dry_run = dry_run

    async def send(self, text: str) -> bool:
        """True if the message reached at least one chat."""
        if self.dry_run:
            log.info("[DRY RUN] would send:\n%s", text)
            return True
        ok_any = False
        for chunk in self._split(text):
            for chat_id in self.chat_ids:
                ok_any |= await self._send_one(chat_id, chunk)
        return ok_any

    async def _send_one(self, chat_id: str, text: str) -> bool:
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        for _ in range(3):
            status, data = await self.http.post_json(url, payload)
            if status == 200 and data and data.get("ok"):
                return True
            if status == 429:
                wait = ((data or {}).get("parameters") or {}).get("retry_after", 5)
                await asyncio.sleep(min(float(wait) + 1, 60))
                continue
            desc = (data or {}).get("description") if isinstance(data, dict) else None
            log.error("Telegram send to %s failed (HTTP %s): %s", chat_id, status, desc)
            return False
        return False

    @staticmethod
    def _split(text: str, limit: int = 4000) -> list[str]:
        if len(text) <= limit:
            return [text]
        parts, cur = [], ""
        for line in text.split("\n"):
            if len(cur) + len(line) + 1 > limit:
                parts.append(cur)
                cur = ""
            cur += line + "\n"
        if cur:
            parts.append(cur)
        return parts
