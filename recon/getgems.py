"""
GetGems recon — public GraphQL API, no auth required.

Endpoint:      https://api.getgems.io/graphql   (POST, application/json)
Collection:    Plush Pepes
Address:       EQBG-g6ahkAUGWpefWbx-D_9sQ8oWbvy6puuq78U2c4NUDFS
               (found via web search / tonviewer / the public getgems.io
               collection URL — NOT obtained by live API introspection,
               since this sandbox cannot reach api.getgems.io at all,
               see recon/REPORT.md)

Schema knowledge below comes from a public third-party client
(amookia/NFTSender, getgems/checker.py on GitHub) that queries this same
endpoint, not from live introspection (introspection may also be
disabled in production — common for Apollo servers — try it first, it's
cheap).

Confirmed-real fields from that source:
    query getNftByAddress($address: String!) {
      nft: alphaNftItemByAddress(address: $address) {
        ...
        maxOffer { offerAddress fullPrice finishAt }
      }
    }

`maxOffer` is per-ITEM, not per-collection. GetGems does not appear to
expose a single "top bid for whole collection" field, so the strategy is:
paginate every item in the collection via alphaNftItemSearch, and take the
max of each item's maxOffer.fullPrice. fullPrice is in nanotons (÷ 1e9 for
TON), per the same source's price-normalization comment.

STATUS: nothing below has been executed against the real API. This sandbox's
egress policy returns 403 for api.getgems.io on every transport tried
(curl, aiohttp would hit the same proxy, WebFetch). Confirm on a host with
real internet access before trusting the query shapes — the collection
filter syntax for alphaNftItemSearch's `query` argument in particular
is a best guess (GetGems' web client likely passes a JSON-encoded filter
string; the exact shape was not recoverable from public sources).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

import aiohttp

from _logutil import log_event

MARKET = "getgems"
GRAPHQL_URL = "https://api.getgems.io/graphql"
PLUSH_PEPE_COLLECTION_ADDRESS = "EQBG-g6ahkAUGWpefWbx-D_9sQ8oWbvy6puuq78U2c4NUDFS"

INTROSPECTION_QUERY = """
query IntrospectionQuery {
  __schema {
    queryType { name }
    types {
      name
      kind
      fields(includeDeprecated: true) { name }
    }
  }
}
"""

# Item-level detail query, confirmed field names (see module docstring).
ITEM_BY_ADDRESS_QUERY = """
query getNftByAddress($address: String!) {
  nft: alphaNftItemByAddress(address: $address) {
    address
    name
    maxOffer { offerAddress fullPrice finishAt }
  }
}
"""

# Best-guess collection search query. The `query` argument's filter-string
# format is UNCONFIRMED — GetGems' own frontend was not reachable to inspect
# (getgems.io itself 403s from this sandbox). Try the JSON-string form first;
# if it 400s, the fallback loop below tries a few alternate shapes.
SEARCH_QUERY = """
query nftSearch($count: Int!, $cursor: String, $query: String, $sort: String) {
  alphaNftItemSearch(first: $count, after: $cursor, query: $query, sort: $sort) {
    edges {
      node {
        address
        name
        maxOffer { offerAddress fullPrice finishAt }
      }
      cursor
    }
    info { hasNextPage }
  }
}
"""

CANDIDATE_SEARCH_FILTERS = [
    json.dumps({"collectionAddress": PLUSH_PEPE_COLLECTION_ADDRESS}),
    json.dumps({"collection": PLUSH_PEPE_COLLECTION_ADDRESS}),
    json.dumps({"collectionAddress": [PLUSH_PEPE_COLLECTION_ADDRESS]}),
    PLUSH_PEPE_COLLECTION_ADDRESS,  # plain address as free-text query
]


async def _post(session: aiohttp.ClientSession, query: str, variables: dict) -> Optional[dict]:
    body = {"query": query, "variables": variables}
    try:
        async with session.post(GRAPHQL_URL, json=body, timeout=aiohttp.ClientTimeout(total=20)) as resp:
            text = await resp.text()
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = {"_non_json_body": text}
            log_event(MARKET, f"POST {query.split()[1] if len(query.split()) > 1 else 'query'} -> HTTP {resp.status}", data)
            if resp.status != 200:
                return None
            return data
    except Exception as exc:  # noqa: BLE001 - recon script, log and continue
        log_event(MARKET, "REQUEST_EXCEPTION", f"{type(exc).__name__}: {exc}")
        return None


async def try_introspection(session: aiohttp.ClientSession) -> Optional[dict]:
    return await _post(session, INTROSPECTION_QUERY, {})


async def get_item_max_offer(session: aiohttp.ClientSession, item_address: str) -> Optional[float]:
    data = await _post(session, ITEM_BY_ADDRESS_QUERY, {"address": item_address})
    if not data:
        return None
    nft = (data.get("data") or {}).get("nft")
    if not nft:
        return None
    offer = nft.get("maxOffer")
    if not offer or offer.get("fullPrice") is None:
        return None
    return float(offer["fullPrice"]) / 1e9


async def get_max_bid_for_plush_pepe(session: aiohttp.ClientSession) -> Optional[float]:
    """Best-effort: paginate the collection via search, take max(maxOffer.fullPrice).

    Returns the max bid in TON, or None if every attempt failed (logged either way).
    """
    best: Optional[float] = None

    for filt in CANDIDATE_SEARCH_FILTERS:
        cursor = None
        pages = 0
        any_edges = False
        while pages < 20:  # hard cap so a bad filter can't loop forever
            data = await _post(
                session,
                SEARCH_QUERY,
                {"count": 50, "cursor": cursor, "query": filt, "sort": "PriceDesc"},
            )
            if not data or data.get("errors"):
                break
            search = (data.get("data") or {}).get("alphaNftItemSearch") or {}
            edges = search.get("edges") or []
            if not edges:
                break
            any_edges = True
            for edge in edges:
                node = edge.get("node") or {}
                offer = node.get("maxOffer") or {}
                price = offer.get("fullPrice")
                if price is not None:
                    ton_price = float(price) / 1e9
                    if best is None or ton_price > best:
                        best = ton_price
            if not (search.get("info") or {}).get("hasNextPage"):
                break
            cursor = edges[-1].get("cursor")
            pages += 1
        if any_edges:
            # This filter shape produced real results; stop trying alternates.
            break

    return best


async def main() -> None:
    async with aiohttp.ClientSession(trust_env=True) as session:
        print("[getgems] introspection attempt...")
        introspection = await try_introspection(session)
        if introspection and not introspection.get("errors"):
            print("[getgems] introspection succeeded, see recon/getgems.log")
        else:
            print("[getgems] introspection unavailable or blocked (logged)")

        best = await get_max_bid_for_plush_pepe(session)
        if best is not None:
            print(f"[getgems] MAX BID for Plush Pepe: {best} TON")
        else:
            print("[getgems] could not obtain a max bid — see recon/getgems.log for raw responses/errors")


if __name__ == "__main__":
    asyncio.run(main())
