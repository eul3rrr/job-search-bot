from __future__ import annotations

import pandas as pd

from job_search import dedup, filters


def _job(title: str, description: str, url: str, site: str = "linkedin", company: str = "Acme") -> dict:
    return {
        "site": site,
        "job_url": url,
        "title": title,
        "company": company,
        "location": "Berlin",
        "description": description,
        "date_posted": None,
    }


def test_description_blacklist_words_do_not_reject_job() -> None:
    df = pd.DataFrame([
        _job(
            "Working Student Machine Learning",
            "You will work with the team lead and develop expertise with our staff.",
            "https://example.test/1",
        )
    ])

    kept, rejected = filters.apply_filter(df)

    assert len(kept) == 1
    assert rejected.empty


def test_title_blacklist_still_rejects_job() -> None:
    df = pd.DataFrame([
        _job("Senior Machine Learning Engineer", "Friendly junior team.", "https://example.test/2")
    ])

    kept, rejected = filters.apply_filter(df)

    assert kept.empty
    assert len(rejected) == 1
    assert "title contained" in rejected.iloc[0]["__reject_reason"]


def test_deduplicate_listings_collapses_cross_board_repost() -> None:
    df = pd.DataFrame([
        _job("Werkstudent AI", "First description", "https://linkedin.test/1", "linkedin"),
        _job(" Werkstudent AI ", "Second description is more complete", "https://indeed.test/9", "indeed"),
    ])

    unique = dedup.deduplicate_listings(df)

    assert len(unique) == 1
    assert unique.iloc[0]["description"] == "Second description is more complete"
