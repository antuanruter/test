"""
Portals recon — closed API, needs a Telegram mini-app auth token (`authData`).

STATUS: ready to run as soon as authData is supplied. Nothing has been
executed (no token, and this sandbox can't reach portals-market.com anyway —
see recon/REPORT.md). Endpoint/field names below are reverse-engineered from
the public portalsmp library (bleach-hub/bleach-hub/portalsmp on GitHub,
archived but the API shape doesn't change often) — not from live testing.

WHAT YOU NEED TO DO TOMORROW (get authData from the mini-app):
  1. Open Telegram (desktop or web.telegram.org), open the Portals mini-app
     (@portals bot -> Market).
  2. Open DevTools (web.telegram.org: the mini-app runs in an <iframe>/webview
     you can inspect directly; desktop Telegram: you may need the app's
     built-in devtools or a proxy like mitmproxy/Charles pointed at the
     webview traffic).
  3. Go to the Network tab, filter for requests to portals-market.com/api/.
  4. Click any request (e.g. one fired when the market list loads) and look
     at Request Headers -> `Authorization`. Its value is the token, in the
     form `tma <long base64/query-string-looking blob>` (Telegram WebApp
     initData, URL-encoded). Copy the WHOLE value including the `tma ` prefix
     if present.
  5. Paste that string into AUTH_DATA_STUB below (or pass it as the
     `auth_data` argument to get_max_bid_for_plush_pepe()).
  Note: this token is time-limited (Telegram initData has a short validity
  window signed by auth_date) — expect to have to re-extract it periodically,
  it is not a long-lived API key.

Confirmed-real (from portalsmp source):

  Base URL: https://portals-market.com/api/
  Auth header: "Authorization": "<authData>"   (send exactly what DevTools shows)

  Collection-level top BID (exactly what we want):
      GET  collection-offers/{collection_id}/top

  All active collection-level offers (for a manual max() cross-check):
      GET  collection-offers/{collection_id}/all

  Plush Pepe collection_id (from portalsmp's hardcoded collections_ids.py):
      8d21b568-63bb-437a-9093-8684c5b63485

  Standard browser-ish headers used by the reference client (Accept,
  Accept-Language, Origin, Referer, User-Agent) — included below. The
  reference client also uses curl_cffi with impersonate="chrome110", implying
  Portals may sit behind similar bot-detection to Tonnel; if requests without
  impersonation get blocked, switch this module to curl_cffi the same way
  tonnel.py does.

UNCONFIRMED: the exact JSON shape of the `top` response (price field name,
currency/asset, whether it's TON-denominated or in "stars"/points). Log the
raw response and adjust the parsing in `_extract_price` below once you have
real data.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import aiohttp

from _logutil import log_event

MARKET = "portals"
API_BASE = "https://portals-market.com/api/"
PLUSH_PEPE_COLLECTION_ID = "8d21b568-63bb-437a-9093-8684c5b63485"

# --- FILL THIS IN TOMORROW (see module docstring for how to get it) ---
AUTH_DATA_STUB = ""  # e.g. "tma user=%7B%22id%22...&auth_date=...&hash=..."
# ------------------------------------------------------------------------

HEADERS_TEMPLATE = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Encoding": "gzip, deflate, br, zstd",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
    "Origin": "https://portals-market.com",
    "Referer": "https://portals-market.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


def _extract_price(payload: Any) -> Optional[float]:
    """Best-effort pull of a numeric price out of an unknown response shape.
    UNCONFIRMED field name — adjust once a real payload has been logged."""
    if payload is None:
        return None
    if isinstance(payload, (int, float)):
        return float(payload)
    if isinstance(payload, dict):
        for key in ("amount", "price", "offer_price", "value", "total"):
            if key in payload and isinstance(payload[key], (int, float, str)):
                try:
                    return float(payload[key])
                except (TypeError, ValueError):
                    continue
        # some APIs wrap the object, e.g. {"offer": {...}} or {"data": {...}}
        for key in ("offer", "data", "top", "result"):
            if key in payload:
                nested = _extract_price(payload[key])
                if nested is not None:
                    return nested
    return None


async def get_max_bid_for_plush_pepe(
    auth_data: str = AUTH_DATA_STUB,
    collection_id: str = PLUSH_PEPE_COLLECTION_ID,
) -> Optional[float]:
    if not auth_data:
        print(
            "[portals] no authData configured — set AUTH_DATA_STUB in "
            "recon/portals.py (or pass auth_data=...) once you've extracted "
            "it from DevTools. See the module docstring for the exact steps."
        )
        log_event(MARKET, "SKIPPED", "no authData provided")
        return None

    headers = dict(HEADERS_TEMPLATE)
    headers["Authorization"] = auth_data
    url = f"{API_BASE}collection-offers/{collection_id}/top"

    try:
        async with aiohttp.ClientSession(trust_env=True) as session:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = {"_non_json_body": text}
                log_event(MARKET, f"GET collection-offers/{collection_id}/top -> HTTP {resp.status}", data)
                if resp.status != 200:
                    return None
    except Exception as exc:  # noqa: BLE001 - recon script, log and continue
        log_event(MARKET, "REQUEST_EXCEPTION", f"{type(exc).__name__}: {exc}")
        return None

    return _extract_price(data)


if __name__ == "__main__":
    import asyncio

    result = asyncio.run(get_max_bid_for_plush_pepe())
    if result is not None:
        print(f"[portals] MAX BID for Plush Pepe: {result}")
    else:
        print("[portals] could not obtain a max bid (missing authData, or see recon/portals.log)")
