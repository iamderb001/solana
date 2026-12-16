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
        self.bot_username = ""

    @property
    def handle(self) -> str:
        return f"@{self.bot_username}" if self.bot_username else "@AlertBot"

    async def _api(self, method: str, payload: dict, timeout=None):
        return await self.http.post_json(f"https://api.telegram.org/bot{self.token}/{method}", payload, timeout)

    async def init(self, commands: list[tuple[str, str]], chat_titles_cb=None) -> None:
        """Learn the bot's username, switch to polling mode, publish the command menu, cache chat titles."""
        if self.dry_run or not self.token:
            return
        st, data = await self._api("getMe", {})
        if st == 200 and data and data.get("ok"):
            self.bot_username = data["result"].get("username", "")
        await self._api("deleteWebhook", {"drop_pending_updates": False})
        await self._api("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in commands]})
        if chat_titles_cb:
            for cid in self.chat_ids:
                st, data = await self._api("getChat", {"chat_id": cid})
                if st == 200 and data and data.get("ok"):
                    r = data["result"]
                    chat_titles_cb(str(cid), r.get("title") or r.get("first_name") or "", r.get("type", ""))

    async def get_updates(self, offset: int, timeout: int = 25):
        """Long-poll for updates. Returns a list, or None on error."""
        st, data = await self._api("getUpdates", {"offset": offset, "timeout": timeout,
                                                  "allowed_updates": ["message"]}, timeout=timeout + 15)
        if st == 200 and data and data.get("ok"):
            return data["result"]
        if st == 409:
            log.error("Telegram 409: another instance is polling this bot token. Stop the other deployment.")
        return None

    async def send_to(self, chat_id, text: str, reply_to=None) -> bool:
        if self.dry_run:
            log.info("[DRY RUN] reply to %s:\n%s", chat_id, text)
            return True
        ok = True
        for chunk in self._split(text):
            ok &= await self._send_one(str(chat_id), chunk, reply_to)
            reply_to = None
        return ok

    async def send_photo(self, chat_id, png: bytes, caption: str, reply_to=None) -> bool:
        if self.dry_run:
            log.info("[DRY RUN] photo (%d bytes) to %s: %s", len(png), chat_id, caption)
            return True
        data = {"chat_id": str(chat_id), "caption": caption[:1000], "parse_mode": "HTML"}
        if reply_to:
            data["reply_to_message_id"] = str(reply_to)
            data["allow_sending_without_reply"] = "true"
        st, resp = await self.http.post_multipart(
            f"https://api.telegram.org/bot{self.token}/sendPhoto", data, {"photo": ("card.png", png, "image/png")})
        if st == 200 and resp and resp.get("ok"):
            return True
        log.error("sendPhoto to %s failed (HTTP %s): %s", chat_id, st, (resp or {}).get("description"))
        return False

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

    async def _send_one(self, chat_id: str, text: str, reply_to=None) -> bool:
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_to:
            payload["reply_to_message_id"] = reply_to
            payload["allow_sending_without_reply"] = True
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
