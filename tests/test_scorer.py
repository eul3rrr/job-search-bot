from __future__ import annotations

from job_search import scorer


def test_build_user_message_keeps_complete_description() -> None:
    description = "A" * 9000 + " REQUIREMENT_AT_END"
    message = scorer._build_user_message({
        "title": "Working Student AI",
        "company": "Acme",
        "location": "Berlin",
        "description": description,
    })

    assert description in message
    assert "REQUIREMENT_AT_END" in message


def test_build_user_message_includes_supplied_candidate_profile() -> None:
    message = scorer._build_user_message(
        {"title": "Data Intern", "description": "Build forecasting models."},
        candidate_profile="Python, statistics, and time-series forecasting.",
    )

    assert "CANDIDATE PROFILE" in message
    assert "Python, statistics, and time-series forecasting." in message


def test_normalize_score_uses_compact_scoring_schema() -> None:
    result = scorer._normalize_score({
        "eligible": True,
        "decision": "apply",
        "score": 78,
        "track": "ml_ai",
        "hard_blockers": [],
        "strengths": ["Python match"],
        "gaps": ["No SQL evidence"],
        "german_requirement": {"level": "required", "evidence": "German B2 required"},
        "hours_fit": {"status": "compatible", "evidence": "20 hours/week"},
        "experience_requirement": {"status": "stretch", "evidence": "Two years preferred"},
        "reason": "Good working-student fit with one gap.",
    })

    assert result.score == 78
    assert result.decision == "apply"
    assert result.german_requirement.evidence == "German B2 required"
    assert not hasattr(result, "cover_letter")
    assert not hasattr(result, "cv_tweaks")


def test_normalize_score_rejects_invalid_decision() -> None:
    try:
        scorer._normalize_score({"decision": "amazing", "score": 99})
    except ValueError as exc:
        assert "decision" in str(exc)
    else:
        raise AssertionError("Expected invalid decision to fail")
