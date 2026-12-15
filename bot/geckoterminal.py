"""GeckoTerminal: new and trending Solana pools (discovery only). Free API, no key."""
from __future__ import annotations

import logging

from .http import Http

log = logging.getLogger("gecko")

BASE = "https://api.geckoterminal.com/api/v2/networks/solana"
HEADERS = {"Accept": "application/json;version=20230302"}


def mints_from_pools(data) -> list[str]:
    out = []
    for pool in (data or {}).get("data", []) if isinstance(data, dict) else []:
        try:
            tid = pool["relationships"]["base_token"]["data"]["id"]  # e.g. "solana_<mint>"
        except (KeyError, TypeError):
            continue
        if isinstance(tid, str) and tid.startswith("solana_"):
            out.append(tid[len("solana_"):])
    return out


class GeckoTerminal:
    def __init__(self, http: Http):
        self.http = http

    async def discover(self, cycle: int) -> dict[str, str]:
        found: dict[str, str] = {}
        data = await self.http.get_json(f"{BASE}/new_pools", params={"page": 1}, limiter="gecko", headers=HEADERS)
        for m in mints_from_pools(data):
            found.setdefault(m, "gecko_new")
        if cycle % 3 == 0:
            data = await self.http.get_json(f"{BASE}/trending_pools", limiter="gecko", headers=HEADERS)
            for m in mints_from_pools(data):
                found.setdefault(m, "gecko_trending")
        return found
