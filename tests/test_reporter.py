from __future__ import annotations

from job_search import reporter
from job_search.scorer import Assessment, Score


def test_report_contains_compact_evaluation_without_application_documents(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(reporter.config.OUTPUT, "reports_dir", tmp_path)
    jobs = [{
        "title": "Working Student AI",
        "company": "Acme",
        "location": "Berlin",
        "site": "linkedin",
        "job_url": "https://example.test/1",
    }]
    scores = [Score(
        eligible=True,
        decision="apply",
        score=78,
        track="ml_ai",
        strengths=["Python match"],
        gaps=["No SQL"],
        german_requirement=Assessment("required", "German B2 required"),
        hours_fit=Assessment("compatible", "20 hours/week"),
        experience_requirement=Assessment("stretch", "Two years preferred"),
        reason="Worth applying.",
    )]

    md_path, json_path = reporter.build_report(jobs, scores, {"fetched": 10, "unique": 7, "eligible": 5, "scored": 1})
    text = md_path.read_text()

    assert "score **78/100**" in text
    assert "German B2 required" in text
    assert "Cover letter" not in text
    assert "CV tweaks" not in text
    assert json_path.exists()


def test_daily_report_is_written_under_daily_subdirectory(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(reporter.config.OUTPUT, "reports_dir", tmp_path)

    md_path, json_path = reporter.build_report([], [], {"newly_scored": 0})

    assert md_path.parent == tmp_path / "daily"
    assert json_path.parent == tmp_path / "daily"


def test_workflow_reports_render_shortlist_and_applied_history(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(reporter.config.OUTPUT, "reports_dir", tmp_path)
    active = [{
        "title": "Working Student AI",
        "company": "Acme",
        "location": "Berlin",
        "job_url": "https://example.test/1",
        "decision": "apply",
        "score": 78,
        "track": "ml_ai",
        "reason": "Worth applying.",
        "strengths": '["Python match"]',
        "gaps": "No SQL\nNo Tableau",
        "hard_blockers": "[]",
        "german_status": "required",
        "german_evidence": "German B2 required",
        "hours_status": "compatible",
        "hours_evidence": "20 hours/week",
        "experience_status": "stretch",
        "experience_evidence": "Two years preferred",
        "first_seen": "2026-08-12T00:00:00Z",
        "last_seen": "2026-08-13T00:00:00Z",
    }]
    applied = [{**active[0], "workflow_updated_at": "2026-08-13T12:00:00Z"}]

    shortlist_path, applied_path = reporter.build_workflow_reports(active, applied)

    assert "Working Student AI" in shortlist_path.read_text()
    assert "First seen: 2026-08-12" in shortlist_path.read_text()
    assert "Worth applying." in shortlist_path.read_text()
    assert "**Strengths:**\n- Python match" in shortlist_path.read_text()
    assert "**Gaps:**\n- No SQL\n- No Tableau" in shortlist_path.read_text()
    assert "German B2 required" in shortlist_path.read_text()
    assert "Applied: 2026-08-13" in applied_path.read_text()


def test_application_history_renders_current_status_and_full_timeline(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(reporter.config.OUTPUT, "reports_dir", tmp_path)
    rejected = [{
        "title": "Machine Learning Working Student",
        "company": "dida",
        "location": "Berlin",
        "job_url": "https://example.test/dida",
        "decision": "strong_apply",
        "score": 91,
        "track": "ml_ai",
        "workflow_status": "rejected",
        "workflow_updated_at": "2026-08-18T12:00:00Z",
        "workflow_notes": "Rejection received",
        "workflow_events": [
            {"status": "applied", "occurred_at": "2026-08-10T10:00:00Z", "notes": "Submitted"},
            {"status": "rejected", "occurred_at": "2026-08-18T12:00:00Z", "notes": "Rejection received"},
        ],
    }]

    _, history_path = reporter.build_workflow_reports([], rejected)
    text = history_path.read_text()

    assert "Current status: **Rejected**" in text
    assert "2026-08-10 — Applied — Submitted" in text
    assert "2026-08-18 — Rejected — Rejection received" in text
