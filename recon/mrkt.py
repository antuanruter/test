"""
MRKT recon — closed API, needs a Telegram mini-app auth token (from initData).

STATUS: ready to run as soon as a token is supplied, WITH ONE IMPORTANT GAP —
unlike Portals, no public/reverse-engineered source found documents a
collection-level "top offer / max bid" endpoint for MRKT. See the "Known
uncertainty" section below before assuming this will just work like
portals.py did.

Reverse-engineered from two public sources (neither is live-tested here —
this sandbox can't reach api.tgmrkt.io, see recon/REPORT.md):
  - boostNT/MRKT-API on GitHub (endpoint/docs repo)
  - TheBrainAir/amrkt on GitHub (async Python client, PyPI: amrkt)

WHAT YOU NEED TO DO TOMORROW (get the token):
  1. Open the MRKT mini-app in Telegram (@tgMRKT bot or similar).
  2. Inspect the webview's network traffic (DevTools on web.telegram.org, or
     a proxy tool for desktop/mobile Telegram) and find the POST to
     https://api.tgmrkt.io/api/v1/auth — its request body is
     {"data": "<raw Telegram WebApp initData string>"}.
  3. You can either:
       a) capture that raw initData string yourself and call this module's
          auth flow (POST /auth with {"data": init_data}) to mint a token, or
       b) just grab the resulting Authorization token directly from a
          later request's headers once the mini-app is logged in.
     The token reportedly stays valid 24h+, so (b) is the faster path.
  4. Set AUTH_TOKEN_STUB below (or pass token=... to the functions here).

Confirmed-real (from the two sources above):
  Base URL: https://api.tgmrkt.io/api/v1
  Auth:     POST /auth   body: {"data": "<initData>"}  -> returns a token
  Listings: POST /gifts/saling  (filterable/sortable, pagination)
  Offers:   POST /offers/create  body: {"price": ..., "giftSaleId": ...}
            POST /offers/cancel  params: {"offerId": ...}
  Headers (from amrkt client): Authorization: <token>,
      Cookie: access_token=<token>, Origin: https://cdn.tgmrkt.io,
      Referer: https://cdn.tgmrkt.io/

Known uncertainty — READ THIS:
  /offers/create takes a `giftSaleId`, i.e. it places YOUR OWN offer against
  one specific existing sale listing. Neither source documents a public
  "current top offer across the collection" field or endpoint (contrast with
  Portals' explicit collection-offers/{id}/top). Two ways to actually get a
  "max bid on Plush Pepe" number out of MRKT, both unverified:
    1. If /gifts/saling's response embeds a per-listing "topOffer"/"bestOffer"
       field for each gift (some marketplaces do), read it off there — check
       the raw JSON logged to recon/mrkt.log for anything offer-shaped.
    2. If not, MRKT may simply not expose that number publicly at all — offers
       might only be visible to the seller who received them
       (myReceivedOffers-style, per-user, in the other two source libraries'
       equivalents). In that case this is a genuine ❌ for MRKT until a
       different endpoint is found, not a bug in this script.
  Do not fabricate a number if `_find_best_offer_field` below comes back
  empty — that means case 2, report it honestly.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import aiohttp

from _logutil import log_event

MARKET = "mrkt"
API_BASE = "https://api.tgmrkt.io/api/v1"

# --- FILL THIS IN TOMORROW (see module docstring for how to get it) ---
AUTH_TOKEN_STUB = ""  # the Authorization header value, once extracted
# ------------------------------------------------------------------------

HEADERS_TEMPLATE = {
    "Content-Type": "application/json",
    "Origin": "https://cdn.tgmrkt.io",
    "Referer": "https://cdn.tgmrkt.io/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


async def auth(init_data: str) -> Optional[str]:
    """POST /auth with raw Telegram initData; returns the bearer token, or None."""
    url = f"{API_BASE}/auth"
    try:
        async with aiohttp.ClientSession(trust_env=True) as session:
            async with session.post(
                url, json={"data": init_data}, headers=HEADERS_TEMPLATE,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = {"_non_json_body": text}
                log_event(MARKET, f"POST /auth -> HTTP {resp.status}", data)
                if resp.status != 200:
                    return None
    except Exception as exc:  # noqa: BLE001
        log_event(MARKET, "REQUEST_EXCEPTION", f"{type(exc).__name__}: {exc}")
        return None

    if isinstance(data, dict):
        for key in ("token", "access_token", "accessToken"):
            if key in data:
                return data[key]
    return None


def _find_best_offer_field(gift: dict) -> Optional[float]:
    """Look for anything offer/bid-shaped on a single /gifts/saling item.
    UNCONFIRMED — no source documents this field existing at all; see the
    module docstring's 'Known uncertainty' section."""
    for key in ("topOffer", "bestOffer", "maxOffer", "highestOffer", "offer"):
        val = gift.get(key)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict):
            for subkey in ("price", "amount", "value"):
                if subkey in val:
                    try:
                        return float(val[subkey])
                    except (TypeError, ValueError):
                        pass
    return None


async def get_max_bid_for_plush_pepe(
    token: str = AUTH_TOKEN_STUB, collection_name: str = "Plush Pepe"
) -> Optional[float]:
    if not token:
        print(
            "[mrkt] no auth token configured — set AUTH_TOKEN_STUB in "
            "recon/mrkt.py (or pass token=...) once extracted. See the "
            "module docstring for the exact steps."
        )
        log_event(MARKET, "SKIPPED", "no auth token provided")
        return None

    headers = dict(HEADERS_TEMPLATE)
    headers["Authorization"] = token
    headers["Cookie"] = f"access_token={token}"

    payload = {
        "collectionNames": [collection_name],
        "count": 50,
        "cursor": None,
    }

    try:
        async with aiohttp.ClientSession(trust_env=True) as session:
            async with session.post(
                f"{API_BASE}/gifts/saling", json=payload, headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = {"_non_json_body": text}
                log_event(MARKET, f"POST /gifts/saling -> HTTP {resp.status}", data)
                if resp.status != 200:
                    return None
    except Exception as exc:  # noqa: BLE001
        log_event(MARKET, "REQUEST_EXCEPTION", f"{type(exc).__name__}: {exc}")
        return None

    items = data if isinstance(data, list) else data.get("gifts") or data.get("items") or []
    best: Optional[float] = None
    for gift in items:
        if not isinstance(gift, dict):
            continue
        val = _find_best_offer_field(gift)
        if val is not None and (best is None or val > best):
            best = val

    if best is None:
        log_event(
            MARKET,
            "NO_OFFER_FIELD_FOUND",
            "no offer/bid-shaped field found on any /gifts/saling item — "
            "MRKT's public API may simply not expose a collection-wide max "
            "bid; see 'Known uncertainty' in the module docstring.",
        )
    return best


if __name__ == "__main__":
    import asyncio

    result = asyncio.run(get_max_bid_for_plush_pepe())
    if result is not None:
        print(f"[mrkt] MAX BID for Plush Pepe: {result}")
    else:
        print("[mrkt] could not obtain a max bid (missing token, endpoint gap, or see recon/mrkt.log)")
