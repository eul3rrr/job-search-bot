"""Dealbreaker filter (Step 1.5).

Only unambiguous title exclusions are deterministic. Descriptions are never
hard-rejected here; the LLM evaluates experience, language, hours, and other
contextual requirements from the complete job description.
"""

from __future__ import annotations

import re

import pandas as pd

from . import config


def _has_any(text: str, terms: list[str]) -> str | None:
    """Return the first matching term, or None."""
    if not text:
        return None
    lower = text.lower()
    for t in terms:
        if t.lower() in lower:
            return t
    return None


def _is_recent(date_posted, max_hours: int) -> bool:
    """Return True if the listing is within max_hours old.

    jobspy's date_posted is a datetime or None. If None, we keep the
    listing (we'd rather over-send than miss).
    """
    if date_posted is None or pd.isna(date_posted):
        return True
    try:
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)
        if hasattr(date_posted, "tzinfo") and date_posted.tzinfo is not None:
            date_posted = date_posted.replace(tzinfo=None)
        age_hours = (now - date_posted).total_seconds() / 3600.0
        return age_hours <= max_hours
    except Exception:
        return True


def apply_filter(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (kept, rejected) dataframes with a `__reject_reason` column
    on the rejected set."""
    if df.empty:
        return df.copy(), df.copy()

    kept_rows = []
    rejected_rows = []

    for _, row in df.iterrows():
        title = row.get("title") or ""
        # Title-only blacklist (senior/lead/manager etc.)
        title_match = _has_any(title, config.TITLE_BLACKLIST)
        if title_match:
            rejected_rows.append({
                **row.to_dict(),
                "__reject_reason": f"title contained {title_match!r}",
            })
            continue


        # Recency — user wants jobs under 3 weeks (504 hours).
        if not _is_recent(row.get("date_posted"), max_hours=504):
            rejected_rows.append({
                **row.to_dict(),
                "__reject_reason": "older than 3 weeks",
            })
            continue

        kept_rows.append(row.to_dict())

    kept = pd.DataFrame(kept_rows) if kept_rows else df.iloc[0:0].copy()
    rejected = pd.DataFrame(rejected_rows) if rejected_rows else df.iloc[0:0].copy()
    return kept.reset_index(drop=True), rejected.reset_index(drop=True)
