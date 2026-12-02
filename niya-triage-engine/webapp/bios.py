"""Client-facing expert bios, keyed by counsellor ref.

Kept as JSON (not a database column) so a deploy can add or edit a biography
without an ALTER on production. Matching still uses the counsellor row; this
file is only what a person reads before they book.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, Optional

from . import settings

BIOS_FILE = settings.PROJECT_ROOT / "data" / "expert_bios.json"


@lru_cache(maxsize=1)
def _all() -> Dict[str, Dict[str, Any]]:
    if not BIOS_FILE.exists():
        return {}
    with open(BIOS_FILE, encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload if isinstance(payload, dict) else {}


def _norm(value: str) -> str:
    return " ".join((value or "").lower().split())


def for_counsellor(ref: str, display_name: str = "") -> Optional[Dict[str, Any]]:
    bios = _all()
    if ref in bios:
        return bios[ref]
    wanted = _norm(display_name)
    if not wanted:
        return None
    for bio in bios.values():
        aliases = [_norm(alias) for alias in bio.get("aliases") or []]
        if wanted in aliases:
            return bio
    return None
