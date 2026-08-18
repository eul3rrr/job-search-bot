from __future__ import annotations

from job_search import config


def test_load_candidate_profile_reads_configured_file(tmp_path, monkeypatch) -> None:
    profile = tmp_path / "candidate.md"
    profile.write_text("Python and data analysis", encoding="utf-8")
    monkeypatch.setenv("JOB_SEARCH_CANDIDATE_PROFILE", str(profile))

    assert config.load_candidate_profile() == "Python and data analysis"
