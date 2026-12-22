"""Strict Wareki (Japanese era) to ISO-8601 date conversion."""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional

_ERA_BASE_YEAR = {
    "令和": 2018,
    "平成": 1988,
    "昭和": 1925,
}

_FULLWIDTH_TRANS = str.maketrans("０１２３４５６７８９", "0123456789")
_WAREKI_RE = re.compile(
    r"^(令和|平成|昭和)\s*(元|\d{1,2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日$"
)


def parse_wareki_to_iso(raw: Optional[str]) -> Optional[str]:
    """Convert Wareki date string to YYYY-MM-DD, or return None without guessing."""
    if not raw:
        return None
    normalized = raw.translate(_FULLWIDTH_TRANS).strip()
    m = _WAREKI_RE.match(normalized)
    if not m:
        return None

    era, year_str, month_str, day_str = m.groups()
    era_year = 1 if year_str == "元" else int(year_str)
    if era_year < 1:
        return None

    year = _ERA_BASE_YEAR[era] + era_year
    month = int(month_str)
    day = int(day_str)
    try:
        parsed = dt.date(year, month, day)
    except ValueError:
        return None
    return parsed.isoformat()
