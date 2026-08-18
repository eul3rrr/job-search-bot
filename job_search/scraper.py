"""Scrape job boards with jobspy.

Wraps the jobspy library to give us a consistent DataFrame shape across
boards. Failures of one (site, query) pair are logged but do not stop the
rest of the scrape.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Iterable

import pandas as pd

from jobspy import scrape_jobs

from . import config

log = logging.getLogger(__name__)


@dataclass
class ScrapeStats:
    total_attempts: int = 0
    total_returned: int = 0
    failed_pairs: list[tuple[str, str, str]] = field(default_factory=list)


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Standardize column names and types across jobspy output."""
    expected_cols = [
        "site", "job_url", "job_url_direct", "title", "company", "location",
        "date_posted", "job_type", "interval", "min_amount", "max_amount",
        "currency", "is_remote", "description", "company_industry",
        "skills", "experience_range",
    ]
    for c in expected_cols:
        if c not in df.columns:
            df[c] = None
    df["description"] = df["description"].fillna("").astype(str)
    df["title"] = df["title"].fillna("").astype(str)
    df["location"] = df["location"].fillna("").astype(str)
    df["company"] = df["company"].fillna("").astype(str)
    return df


def scrape_all(
    queries: Iterable[str] | None = None,
    locations: Iterable[str] | None = None,
    sites: Iterable[str] | None = None,
    results_wanted: int | None = None,
    hours_old: int | None = None,
    sleep_between: float = 1.5,
) -> tuple[pd.DataFrame, ScrapeStats]:
    """Run all (site, query, location) combinations and return one merged DF.

    Failures of one combo are logged; the rest continue. We add a short
    sleep between calls because aggressive jobspy use can get
    rate-limited.
    """
    queries = list(queries or config.SEARCH_QUERIES)
    locations = list(locations or config.LOCATIONS)
    sites = list(sites or config.SITES)
    results_wanted = results_wanted or config.RESULTS_PER_QUERY
    hours_old = hours_old or config.HOURS_OLD

    frames: list[pd.DataFrame] = []
    stats = ScrapeStats()

    for site in sites:
        for query in queries:
            for location in locations:
                stats.total_attempts += 1
                try:
                    log.info(
                        "Scraping [%s] %r in %r (results_wanted=%d, hours_old=%d)",
                        site, query, location, results_wanted, hours_old,
                    )
                    df = scrape_jobs(
                        site_name=[site],
                        search_term=query,
                        location=location,
                        results_wanted=results_wanted,
                        hours_old=hours_old,
                        country_indeed="Germany",
                        linkedin_fetch_description=True,
                    )
                    if df is None or len(df) == 0:
                        log.info("  → 0 results")
                        continue
                    df = _normalize(df)
                    df["__query"] = query
                    df["__search_location"] = location
                    frames.append(df)
                    stats.total_returned += len(df)
                    log.info("  → %d jobs", len(df))
                except Exception as e:
                    log.warning("Scrape failed: %s / %r / %r — %s",
                                site, query, location, e)
                    stats.failed_pairs.append((site, query, location))
                if sleep_between:
                    time.sleep(sleep_between)

    if not frames:
        return pd.DataFrame(), stats

    merged = pd.concat(frames, ignore_index=True)
    # Some boards re-list the same job across queries. Keep raw for now —
    # dedup happens in the dedup module.
    return merged, stats
