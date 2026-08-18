from __future__ import annotations

import json

import pandas as pd

from job_search import pipeline
from job_search.scorer import Assessment, Score


def _frame() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "site": "linkedin",
            "job_url": "https://example.test/1",
            "title": "Working Student AI",
            "company": "Acme",
            "location": "Berlin",
            "description": "Full description",
            "date_posted": None,
            "__query": "working student ai",
        },
        {
            "site": "indeed",
            "job_url": "https://example.test/2",
            "title": "Working Student AI",
            "company": "Acme",
            "location": "Berlin",
            "description": "Longer full description",
            "date_posted": None,
            "__query": "ai",
        },
        {
            "site": "linkedin",
            "job_url": "https://example.test/3",
            "title": "Senior AI Engineer",
            "company": "Other",
            "location": "Berlin",
            "description": "Description",
            "date_posted": None,
            "__query": "ai",
        },
    ])


def _score() -> Score:
    return Score(
        eligible=True,
        decision="apply",
        score=80,
        track="ml_ai",
        german_requirement=Assessment("none"),
        hours_fit=Assessment("compatible"),
        experience_requirement=Assessment("compatible"),
        reason="Good fit",
    )


def test_pipeline_deduplicates_then_title_filters_and_scores_complete_listing(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "state.sqlite"
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(pipeline.config, "STATE_DB", db_path)
    monkeypatch.setattr(pipeline.config.OUTPUT, "reports_dir", reports)
    monkeypatch.setattr(pipeline.scraper, "scrape_all", lambda: (_frame(), type("S", (), {"failed_pairs": []})()))
    captured = []
    monkeypatch.setattr(
        pipeline.scorer, "score_one",
        lambda row: captured.append(row) or _score(),
    )

    result = pipeline.run(limit=None)

    assert result["stats"]["unique"] == 2
    assert result["stats"]["eligible"] == 1
    assert result["stats"]["scored"] == 1
    assert captured[0]["description"] == "Longer full description"


def test_later_run_daily_report_contains_only_new_jobs_and_shortlist_keeps_both(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "state.sqlite"
    reports = tmp_path / "reports"
    reports.mkdir()
    frame = pd.DataFrame([
        {
            "site": "linkedin", "job_url": "https://example.test/a",
            "title": "Working Student A", "company": "Acme", "location": "Berlin",
            "description": "Description A", "__query": "student",
        },
        {
            "site": "linkedin", "job_url": "https://example.test/b",
            "title": "Working Student B", "company": "Beta", "location": "Berlin",
            "description": "Description B", "__query": "student",
        },
    ])
    monkeypatch.setattr(pipeline.config, "STATE_DB", db_path)
    monkeypatch.setattr(pipeline.config.OUTPUT, "reports_dir", reports)
    monkeypatch.setattr(
        pipeline.scraper, "scrape_all",
        lambda: (frame, type("S", (), {"failed_pairs": []})()),
    )
    monkeypatch.setattr(pipeline.scorer, "score_one", lambda row: _score())

    pipeline.run(limit=1)
    result = pipeline.run()
    payload = json.loads(open(result["json_path"]).read())
    shortlist = open(result["shortlist_path"]).read()

    assert result["stats"]["newly_scored"] == 1
    assert result["stats"]["scored"] == 2
    assert result["stats"]["remaining_unevaluated"] == 0
    assert {entry["job"]["job_url"] for entry in payload["jobs"]} == {
        "https://example.test/b"
    }
    assert "https://example.test/a" in shortlist
    assert "https://example.test/b" in shortlist


def test_scoring_failure_is_recorded_without_losing_other_results(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "state.sqlite"
    reports = tmp_path / "reports"
    reports.mkdir()
    frame = pd.DataFrame([
        {
            "site": "linkedin", "job_url": f"https://example.test/{suffix}",
            "title": f"Working Student {suffix}", "company": "Acme",
            "location": "Berlin", "description": f"Description {suffix}",
            "__query": "student",
        }
        for suffix in ("bad", "good")
    ])
    monkeypatch.setattr(pipeline.config, "STATE_DB", db_path)
    monkeypatch.setattr(pipeline.config.OUTPUT, "reports_dir", reports)
    monkeypatch.setattr(
        pipeline.scraper, "scrape_all",
        lambda: (frame, type("S", (), {"failed_pairs": []})()),
    )

    def score_one(row):
        if row["job_url"].endswith("bad"):
            raise RuntimeError("model unavailable")
        return _score()

    monkeypatch.setattr(pipeline.scorer, "score_one", score_one)
    result = pipeline.run()

    assert result["stats"]["newly_scored"] == 1
    assert result["stats"]["scoring_failed"] == 1
    assert result["stats"]["remaining_unevaluated"] == 1
    assert result["stats"]["scored"] == 1


def test_update_workflow_supports_rejected_status(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "state.sqlite"
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(pipeline.config, "STATE_DB", db_path)
    monkeypatch.setattr(pipeline.config.OUTPUT, "reports_dir", reports)
    state = pipeline.dedup.State()
    url = "https://example.test/rejected"
    state.record_discovered("linkedin", url, "Working Student ML", "dida", "Berlin", "ml")
    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", url, _score())
    state.mark_applied(url, "Submitted")
    state.close()

    result = pipeline.update_workflow(url, "rejected", "Rejection received")

    history = open(result["applied_path"]).read()
    assert "Current status: **Rejected**" in history
    assert "Submitted" in history
    assert "Rejection received" in history
