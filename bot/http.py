"""Small async HTTP helper with per-host rate limiting and retries."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

import httpx

log = logging.getLogger("http")


class RateLimiter:
    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last + self.min_interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


class Http:
    def __init__(self, limits: dict[str, float], timeout: float = 15.0):
        self.client = httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "solana-alert-bot/1.0", "Accept": "application/json"},
        )
        self.limiters = {k: RateLimiter(v) for k, v in limits.items()}

    async def get_json(self, url: str, params: Optional[dict] = None, limiter: Optional[str] = None,
                       headers: Optional[dict] = None, retries: int = 3) -> Any:
        """Return parsed JSON, or None if the request ultimately failed / 404."""
        for attempt in range(retries):
            if limiter and limiter in self.limiters:
                await self.limiters[limiter].wait()
            try:
                r = await self.client.get(url, params=params, headers=headers)
            except httpx.HTTPError as e:
                log.warning("GET %s failed: %s", url, e.__class__.__name__)
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError:
                    log.warning("GET %s returned invalid JSON", url)
                    return None
            if r.status_code == 429:
                try:
                    wait = float(r.headers.get("Retry-After", 3 * (attempt + 1)))
                except ValueError:
                    wait = 3 * (attempt + 1)
                log.warning("429 from %s, waiting %.0fs", url, wait)
                await asyncio.sleep(min(wait, 30))
                continue
            if r.status_code == 404:
                return None
            if r.status_code >= 500:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            log.warning("GET %s -> HTTP %s", url, r.status_code)
            return None
        return None

    async def post_json(self, url: str, payload: dict, timeout: Optional[float] = None) -> tuple[int, Any]:
        kw = {} if timeout is None else {"timeout": timeout}
        try:
            r = await self.client.post(url, json=payload, **kw)
        except httpx.HTTPError as e:
            log.warning("POST failed: %s", e.__class__.__name__)
            return 0, None
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None

    async def post_multipart(self, url: str, data: dict, files: dict, timeout: float = 60.0) -> tuple[int, Any]:
        try:
            r = await self.client.post(url, data=data, files=files, timeout=timeout)
        except httpx.HTTPError as e:
            log.warning("multipart POST failed: %s", e.__class__.__name__)
            return 0, None
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None

    async def close(self) -> None:
        await self.client.aclose()
