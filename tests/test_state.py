from __future__ import annotations

from pathlib import Path

from job_search.dedup import State
from job_search.scorer import Assessment, Score


def _score() -> Score:
    return Score(
        eligible=True,
        decision="apply",
        score=77,
        track="ml_ai",
        strengths=["Python"],
        gaps=["SQL"],
        german_requirement=Assessment("none"),
        hours_fit=Assessment("compatible", "20 hours"),
        experience_requirement=Assessment("compatible"),
        reason="Worth applying.",
    )


def test_discovered_job_is_not_evaluated_until_score_is_saved(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    state.record_discovered(
        site="linkedin",
        job_url="https://example.test/1",
        title="Working Student AI",
        company="Acme",
        location="Berlin",
        query="working student ai",
    )

    assert state.is_discovered("linkedin", "https://example.test/1", "")
    assert not state.is_evaluated("linkedin", "https://example.test/1")

    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", "https://example.test/1", _score())

    assert state.is_evaluated("linkedin", "https://example.test/1")
    state.close()


def test_cross_board_content_identity_is_discovered(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    state.record_discovered(
        site="linkedin",
        job_url="https://linkedin.test/1",
        title="Werkstudent AI",
        company="Acme",
        location="Berlin",
        query="ai",
    )
    content_hash = State.content_hash("Werkstudent AI", "Acme", "Berlin")

    assert state.is_discovered("indeed", "https://indeed.test/2", content_hash)
    state.close()


def test_cross_board_repost_of_evaluated_job_is_already_evaluated(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    content_hash = State.content_hash("Werkstudent AI", "Acme", "Berlin")
    state.record_discovered(
        site="linkedin",
        job_url="https://linkedin.test/1",
        title="Werkstudent AI",
        company="Acme",
        location="Berlin",
        query="ai",
    )
    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", "https://linkedin.test/1", content_hash, _score())

    assert state.is_evaluated("indeed", "https://indeed.test/2", content_hash)
    state.close()


def test_applied_job_is_removed_from_active_opportunities_but_kept_in_history(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    url = "https://example.test/applied"
    state.record_discovered(
        site="linkedin",
        job_url=url,
        title="Working Student AI",
        company="Acme",
        location="Berlin",
        query="ai",
    )
    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", url, _score())

    state.mark_applied(url, notes="Submitted through company site")

    assert state.active_opportunities(min_score=60) == []
    history = state.application_history()
    assert len(history) == 1
    assert history[0]["job_url"] == url
    assert history[0]["workflow_status"] == "applied"
    assert history[0]["workflow_notes"] == "Submitted through company site"
    state.close()


def test_rejection_preserves_full_application_timeline(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    url = "https://example.test/rejected"
    state.record_discovered(
        site="linkedin",
        job_url=url,
        title="Machine Learning Working Student",
        company="dida",
        location="Berlin",
        query="ml",
    )
    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", url, _score())

    state.mark_applied(url, notes="Application submitted")
    state.mark_rejected(url, notes="Rejection received")

    history = state.application_history()
    assert len(history) == 1
    assert history[0]["workflow_status"] == "rejected"
    assert [event["status"] for event in history[0]["workflow_events"]] == [
        "applied",
        "rejected",
    ]
    assert history[0]["workflow_events"][1]["notes"] == "Rejection received"
    state.close()


def test_dismissed_job_is_removed_from_active_opportunities(tmp_path: Path) -> None:
    state = State(tmp_path / "state.sqlite")
    url = "https://example.test/dismissed"
    state.record_discovered(
        site="linkedin",
        job_url=url,
        title="Working Student AI",
        company="Acme",
        location="Berlin",
        query="ai",
    )
    run_id = state.start_run()
    state.save_evaluation(run_id, "linkedin", url, _score())

    state.mark_dismissed(url)

    assert state.active_opportunities(min_score=60) == []
    assert state.application_history() == []
    state.close()
