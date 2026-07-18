"""
Tonnel recon — behind Cloudflare, needs curl_cffi with a browser TLS
impersonation profile to get past the bot challenge (plain requests/aiohttp
get HTTP 403 from Cloudflare before ever reaching the app).

IMPORTANT: bypassing Cloudflare's bot-management this way only replays the
same public read-only marketplace data a real browser sees — it does not
reach anything private. Still, this pattern (impersonated TLS fingerprint
against a site that explicitly challenges non-browser clients) is against
most sites' terms of service by default; make sure that's acceptable for
your use case before running this against production at any real volume.

Everything here is reverse-engineered from the public tonnelmp library
(bleach-hub/tonnelmp on GitHub, also on PyPI) — not from live testing.
This sandbox cannot reach gifts2.tonnel.network (proxy returns 403 for the
egress policy, independent of Cloudflare), so nothing below has been
executed for real. Run it from a host with real internet access.

Confirmed-real (from tonnelmp source):

  Endpoint (listings AND auctions share it): POST
      https://gifts2.tonnel.network/api/pageGifts

  Regular listing filter (base, always present):
      {"price": {"$exists": true}, "refunded": {"$ne": true},
       "buyer": {"$exists": false}, "export_at": {"$exists": true},
       "asset": "TON"}

  Auction/bid filter (this is what we want — "offer/bid" = active auction):
      {"auction_id": {"$exists": true}, "status": "active", "asset": "TON"}
      + "gift_name": "Plush Pepe" to scope to the collection

  Sort for highest current bid:
      sort = '{"bidHistory.amount":-1,"gift_id":-1}'

  Bid-mutation endpoints live on a DIFFERENT domain (gifts.coffin.meme, not
  gifts2.tonnel.network) — not needed just to *read* the current max bid,
  listed here for completeness / future write-side work:
      POST https://gifts.coffin.meme/api/auction/create
      POST https://gifts.coffin.meme/api/auction/bid
      POST https://gifts.coffin.meme/api/auction/cancel

  Headers used by the reference client:
      content-type: application/json
      origin:  https://market.tonnel.network
      referer: https://market.tonnel.network/
      user-agent: <a real browser UA — curl_cffi's impersonate handles the
                   TLS/JA3 fingerprint side, but the UA header itself should
                   still look like the impersonated browser>

UNCONFIRMED: whether the response items expose `bidHistory` (an array) with
the current top bid inline, or whether the top bid must be read off a
separate field. Log the raw JSON and check — the sort key
`bidHistory.amount` strongly implies each auction document has a
`bidHistory` list of `{amount, ...}` bids; the max is presumably
`bidHistory[0].amount` once sorted, or requires a max() over the list.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from curl_cffi import requests as curl_requests

from _logutil import log_event

MARKET = "tonnel"
PAGE_GIFTS_URL = "https://gifts2.tonnel.network/api/pageGifts"

HEADERS = {
    "content-type": "application/json",
    "origin": "https://market.tonnel.network",
    "referer": "https://market.tonnel.network/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}

AUCTION_FILTER_TEMPLATE = {
    "auction_id": {"$exists": True},
    "status": "active",
    "asset": "TON",
}

HIGHEST_BID_SORT = json.dumps({"bidHistory.amount": -1, "gift_id": -1})


def _post(session: curl_requests.Session, payload: dict) -> Optional[Any]:
    try:
        resp = session.post(
            PAGE_GIFTS_URL,
            json=payload,
            headers=HEADERS,
            impersonate="chrome124",
            timeout=20,
        )
        try:
            data = resp.json()
        except Exception:
            data = {"_non_json_body": resp.text}
        log_event(MARKET, f"POST pageGifts (auction filter) -> HTTP {resp.status_code}", data)
        if resp.status_code != 200:
            return None
        return data
    except Exception as exc:  # noqa: BLE001 - recon script, log and continue
        log_event(MARKET, "REQUEST_EXCEPTION", f"{type(exc).__name__}: {exc}")
        return None


def get_max_bid_for_plush_pepe(gift_name: str = "Plush Pepe") -> Optional[float]:
    """Return the highest current auction bid (TON) for `gift_name`, or None."""
    filt = dict(AUCTION_FILTER_TEMPLATE)
    filt["gift_name"] = gift_name

    payload = {
        "page": 1,
        "limit": 30,
        "sort": HIGHEST_BID_SORT,
        "filter": json.dumps(filt),
        "price_range": None,
        "ref": 0,
        "user_auth": "",
    }

    with curl_requests.Session() as session:
        data = _post(session, payload)

    if not data:
        return None

    items = data if isinstance(data, list) else data.get("gifts") or data.get("data") or []
    if not items:
        return None

    best: Optional[float] = None
    for item in items:
        bid_history = item.get("bidHistory") or []
        amounts = [b.get("amount") for b in bid_history if isinstance(b, dict) and b.get("amount") is not None]
        if amounts:
            top = max(amounts)
            if best is None or top > best:
                best = float(top)
        elif item.get("price") is not None and best is None:
            # Fallback if the schema doesn't nest bids under bidHistory —
            # log this case, it means the field-name guess above is wrong.
            log_event(MARKET, "SCHEMA_MISMATCH", "no bidHistory field on auction item; inspect raw log")

    return best


if __name__ == "__main__":
    result = get_max_bid_for_plush_pepe()
    if result is not None:
        print(f"[tonnel] MAX BID for Plush Pepe: {result} TON")
    else:
        print("[tonnel] could not obtain a max bid — see recon/tonnel.log for raw responses/errors")
