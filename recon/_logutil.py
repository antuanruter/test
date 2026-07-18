"""Shared raw-response logger used by all four recon modules.

Every HTTP attempt (request + response, or the exception if the request
never completed) is appended to recon/<market>.log as a timestamped JSON
block, so the full trail survives even if a later step in the script
crashes.
"""
from __future__ import annotations

import datetime
import json
import os

LOG_DIR = os.path.dirname(os.path.abspath(__file__))


def log_path(market: str) -> str:
    return os.path.join(LOG_DIR, f"{market}.log")


def log_event(market: str, label: str, payload) -> None:
    """Append one timestamped, human-readable JSON block to recon/<market>.log."""
    ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if isinstance(payload, (dict, list)):
        body = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        body = str(payload)
    with open(log_path(market), "a", encoding="utf-8") as f:
        f.write(f"\n===== {ts} | {label} =====\n{body}\n")
