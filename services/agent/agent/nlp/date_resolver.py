"""
Asia/Kolkata date & period resolution for voice queries and ledger proposals.

All dates are resolved in IST (`Asia/Kolkata`). Future dates and dates older
than 60 days are flagged for explicit user confirmation.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    IST: tzinfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Windows Python without tzdata pkg; India observes fixed UTC+05:30 (no DST).
    IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")
MAX_BACKDATE_DAYS = 60


@dataclass(frozen=True)
class ResolvedDate:
    work_date: date
    needs_confirmation: bool
    flag_reason: str | None = None  # "future_date" | "older_than_60_days" | None


@dataclass(frozen=True)
class ResolvedPeriod:
    since: date | None
    until: date | None
    label_key: str  # "this_month" | "last_month" | "this_week" | "today" | "all" | "range"


def today_ist() -> date:
    """Return current calendar date in Asia/Kolkata."""
    return datetime.now(IST).date()


def resolve_day_ref(
    day_ref: str | None, *, today: date | None = None, transcript: str = ""
) -> ResolvedDate:
    """
    Resolve `day_ref` ('today' | 'yesterday' | 'day_before' | 'YYYY-MM-DD') in Asia/Kolkata.
    If LLM omitted `day_ref` (defaulting to 'today') while the user explicitly spoke a past
    day marker ('kal', 'parso', 'parva'), infer from `transcript`.
    Raises ValueError on malformed ISO dates.
    """
    ref_today = today or today_ist()
    raw = (day_ref or "today").strip().lower()

    if raw in ("today", "aaj", "आज") and transcript:
        low_tx = f" {transcript.lower()} "
        if not any(tok in low_tx for tok in (" aaj ", " आज ", " today ")):
            if any(
                tok in low_tx
                for tok in (" परसों ", " parso ", " parson ", " परवा ", " परवाचे ", " parva ")
            ):
                raw = "day_before"
            elif any(tok in low_tx for tok in (" कल ", " kal ", " काल ", " yesterday ")):
                raw = "yesterday"

    if raw in ("today", "aaj", "आज"):
        resolved = ref_today
    elif raw in ("yesterday", "kal", "काल", "कल"):
        resolved = ref_today - timedelta(days=1)
    elif raw in ("day_before", "parso", "परसों", "परवा"):
        resolved = ref_today - timedelta(days=2)
    else:
        # Handle optional "iso:" prefix or bare YYYY-MM-DD
        iso_part = raw.removeprefix("iso:").strip()
        resolved = date.fromisoformat(iso_part)

    if resolved > ref_today:
        return ResolvedDate(work_date=resolved, needs_confirmation=True, flag_reason="future_date")
    if (ref_today - resolved).days > MAX_BACKDATE_DAYS:
        return ResolvedDate(
            work_date=resolved, needs_confirmation=True, flag_reason="older_than_60_days"
        )
    return ResolvedDate(work_date=resolved, needs_confirmation=False, flag_reason=None)


def resolve_period(period: str | None, *, today: date | None = None) -> ResolvedPeriod:
    """
    Resolve a query period ('this_month', 'last_month', 'this_week', 'today',
    'all', or 'YYYY-MM-DD..YYYY-MM-DD') in Asia/Kolkata.
    """
    ref_today = today or today_ist()
    raw = (period or "all").strip().lower()

    if raw in ("all", "", "total"):
        return ResolvedPeriod(since=None, until=None, label_key="all")

    if raw in ("today", "aaj"):
        return ResolvedPeriod(since=ref_today, until=ref_today, label_key="today")

    if raw in ("this_week", "week"):
        start = ref_today - timedelta(days=ref_today.weekday())
        return ResolvedPeriod(since=start, until=ref_today, label_key="this_week")

    if raw in ("this_month", "month", "current_month"):
        start = ref_today.replace(day=1)
        return ResolvedPeriod(since=start, until=ref_today, label_key="this_month")

    if raw in ("last_month", "previous_month"):
        first_this = ref_today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return ResolvedPeriod(since=first_prev, until=last_prev, label_key="last_month")

    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*(?:\.\.|to|/)\s*(\d{4}-\d{2}-\d{2})", raw)
    if m:
        d1 = date.fromisoformat(m.group(1))
        d2 = date.fromisoformat(m.group(2))
        if d1 > d2:
            d1, d2 = d2, d1
        return ResolvedPeriod(since=d1, until=d2, label_key="range")

    # Single YYYY-MM month filter
    m_ym = re.fullmatch(r"(\d{4})-(\d{2})", raw)
    if m_ym:
        y, mo = int(m_ym.group(1)), int(m_ym.group(2))
        last_day = calendar.monthrange(y, mo)[1]
        return ResolvedPeriod(since=date(y, mo, 1), until=date(y, mo, last_day), label_key="range")

    return ResolvedPeriod(since=None, until=None, label_key="all")
