"""Quality-first LLM scoring for complete job descriptions.

The scorer deliberately does one job only: evaluate interview/application fit.
It does not draft cover letters or modify the CV. The active Hermes
OpenAI-Codex OAuth provider runs gpt-5.6-sol for each listing.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass, field

from . import config

log = logging.getLogger(__name__)

MODEL = "gpt-5.6-sol"
PROVIDER = "openai-codex"
_VALID_DECISIONS = {"strong_apply", "apply", "borderline", "skip"}
_VALID_TRACKS = {"ml_ai", "it_support", "other"}


@dataclass
class Assessment:
    status: str
    evidence: str = ""


@dataclass
class Score:
    eligible: bool
    decision: str
    score: int
    track: str
    hard_blockers: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    german_requirement: Assessment = field(default_factory=lambda: Assessment("none"))
    hours_fit: Assessment = field(default_factory=lambda: Assessment("unclear"))
    experience_requirement: Assessment = field(default_factory=lambda: Assessment("unclear"))
    reason: str = ""
    raw: dict = field(default_factory=dict)


SYSTEM_PROMPT = """You evaluate job listings against the supplied candidate profile. Optimize for the candidate's realistic chance of receiving an interview, not keyword overlap.

Do not invent experience or infer skills merely because the listing mentions them.

Evaluate the COMPLETE description. German, experience, hours, location, and role type are LLM judgments, not deterministic keyword filters. Quote exact evidence for those judgments when the listing supplies it. If information is absent, say "unclear" and leave evidence empty; never invent a requirement.

Score 0-100 for interview probability:
- 85-100 strong_apply: unusually strong and realistic.
- 70-84 apply: worthwhile application.
- 50-69 borderline: possible, but meaningful concerns.
- 0-49 skip: poor use of application time.

Return exactly one JSON object with this schema:
{
  "eligible": true,
  "decision": "strong_apply | apply | borderline | skip",
  "score": 0,
  "track": "ml_ai | it_support | other",
  "hard_blockers": ["..."],
  "strengths": ["..."],
  "gaps": ["..."],
  "german_requirement": {"status": "none | preferred | required | fluent", "evidence": "exact quote or empty"},
  "hours_fit": {"status": "compatible | unclear | incompatible", "evidence": "exact quote or empty"},
  "experience_requirement": {"status": "compatible | stretch | incompatible | unclear", "evidence": "exact quote or empty"},
  "reason": "A concise explanation of the recommendation."
}

Rules:
- eligible means the role remains a realistic use of application time after considering all evidence.
- Keep strengths, gaps, and blockers to at most 4 concise items each.
- Do not write a cover letter or suggest CV edits.
- Return JSON only, without markdown fences."""


USER_PROMPT_TEMPLATE = """Evaluate this listing.

CANDIDATE PROFILE:
{candidate_profile}

Title: {title}
Company: {company}
Location: {location}
Site: {site}
Job type: {job_type}
Remote: {is_remote}
Date posted: {date_posted}
Salary: {salary}
Skills extracted by board: {skills}
Company industry: {company_industry}
URL: {job_url}

COMPLETE JOB DESCRIPTION:
{description}"""


def _build_user_message(row: dict, candidate_profile: str = "") -> str:
    salary = ""
    if row.get("min_amount") or row.get("max_amount"):
        salary = f"{row.get('min_amount') or ''}–{row.get('max_amount') or ''} {row.get('currency') or ''}".strip()
    return USER_PROMPT_TEMPLATE.format(
        candidate_profile=candidate_profile,
        title=row.get("title", ""),
        company=row.get("company", ""),
        location=row.get("location", ""),
        site=row.get("site", ""),
        job_type=row.get("job_type", ""),
        is_remote=row.get("is_remote", ""),
        date_posted=row.get("date_posted", ""),
        salary=salary,
        skills=row.get("skills", ""),
        company_industry=row.get("company_industry", ""),
        job_url=row.get("job_url", ""),
        description=row.get("description") or "",
    )


def _call_model(system: str, user: str, retries: int = 1) -> str:
    """Run one OAuth-backed Hermes one-shot with gpt-5.6-sol."""
    prompt = f"{system}\n\n{user}"
    command = [
        "hermes", "-z", prompt,
        "--provider", PROVIDER,
        "--model", MODEL,
        "--reasoning", "medium",
        "--ignore-rules",
    ]
    last_error = ""
    for attempt in range(retries + 1):
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout.strip()
        last_error = (completed.stderr or completed.stdout).strip()
        if attempt < retries:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Hermes scoring failed: {last_error[:500]}")


_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        match = _JSON_RE.search(text)
        if match:
            try:
                value = json.loads(match.group(0))
                return value if isinstance(value, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def _assessment(value: object, default: str) -> Assessment:
    if not isinstance(value, dict):
        return Assessment(default)
    return Assessment(
        status=str(value.get("status", default) or default).strip().lower(),
        evidence=str(value.get("evidence", "") or "").strip(),
    )


def _normalize_score(data: dict) -> Score:
    decision = str(data.get("decision", "") or "").strip().lower()
    if decision not in _VALID_DECISIONS:
        raise ValueError(f"Invalid decision: {decision!r}")
    track = str(data.get("track", "other") or "other").strip().lower()
    if track not in _VALID_TRACKS:
        track = "other"
    raw_score = float(data.get("score", 0) or 0)
    score = max(0, min(100, round(raw_score)))
    return Score(
        eligible=bool(data.get("eligible", decision in {"strong_apply", "apply"})),
        decision=decision,
        score=score,
        track=track,
        hard_blockers=[str(x).strip() for x in (data.get("hard_blockers") or [])][:4],
        strengths=[str(x).strip() for x in (data.get("strengths") or [])][:4],
        gaps=[str(x).strip() for x in (data.get("gaps") or [])][:4],
        german_requirement=_assessment(data.get("german_requirement"), "none"),
        hours_fit=_assessment(data.get("hours_fit"), "unclear"),
        experience_requirement=_assessment(data.get("experience_requirement"), "unclear"),
        reason=str(data.get("reason", "") or "").strip(),
        raw=data,
    )


def score_one(row: dict) -> Score:
    if not str(row.get("description") or "").strip():
        raise ValueError("Cannot score a listing without a description")
    text = _call_model(
        SYSTEM_PROMPT,
        _build_user_message(row, candidate_profile=config.load_candidate_profile()),
    )
    parsed = _extract_json(text)
    if not parsed:
        raise ValueError(f"Model returned malformed JSON: {text[:300]}")
    return _normalize_score(parsed)


def score_batch(rows: list[dict], sleep_between: float = 0.2) -> list[Score]:
    scores: list[Score] = []
    for index, row in enumerate(rows):
        scores.append(score_one(row))
        if sleep_between and index < len(rows) - 1:
            time.sleep(sleep_between)
    return scores


__all__ = ["Assessment", "Score", "score_one", "score_batch"]
