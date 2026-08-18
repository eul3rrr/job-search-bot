"""Render compact scoring-calibration reports as Markdown and JSON."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from . import config
from .scorer import Score


def build_report(jobs: list[dict], scores: list[Score], stats: dict) -> tuple[Path, Path]:
    rows = sorted(zip(jobs, scores), key=lambda pair: pair[1].score, reverse=True)
    today = dt.date.today().isoformat()
    daily_dir = config.OUTPUT.reports_dir / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    md_path = daily_dir / f"{today}.md"
    json_path = daily_dir / f"{today}.json"

    lines = [
        f"# Ranked job opportunities — {today}",
        "",
        "## Summary",
        "",
        f"- Fetched rows: {stats.get('fetched', '?')}",
        f"- Unique listings: {stats.get('unique', '?')}",
        f"- Passed deterministic title filter: {stats.get('eligible', '?')}",
        f"- Newly evaluated and ranked: {len(scores)}",
        f"- Previously evaluated among current listings: "
        f"{max(0, stats.get('scored', len(scores)) - len(scores))}",
        f"- Remaining unevaluated: {stats.get('remaining_unevaluated', 0)}",
        f"- Scoring failures: {stats.get('scoring_failed', 0)}",
        "",
    ]

    for rank, (job, score) in enumerate(rows, start=1):
        title = str(job.get("title") or "(no title)").strip()
        company = str(job.get("company") or "").strip()
        location = str(job.get("location") or "").strip()
        url = job.get("job_url") or job.get("job_url_direct") or ""
        lines.extend([
            f"## {rank}. {title} — {company}",
            "",
            f"**{score.decision}** • score **{score.score}/100** • {score.track} • {location}",
            "",
        ])
        if url:
            lines.extend([str(url), ""])
        if score.reason:
            lines.extend([score.reason, ""])
        _bullets(lines, "Strengths", score.strengths)
        _bullets(lines, "Gaps", score.gaps)
        _bullets(lines, "Hard blockers", score.hard_blockers)
        _assessment(lines, "German", score.german_requirement.status, score.german_requirement.evidence)
        _assessment(lines, "Hours", score.hours_fit.status, score.hours_fit.evidence)
        _assessment(
            lines,
            "Experience",
            score.experience_requirement.status,
            score.experience_requirement.evidence,
        )

    md_path.write_text("\n".join(lines))
    payload = {
        "stats": stats,
        "model": "gpt-5.6-sol",
        "jobs": [
            {"job": _json_safe(job), "evaluation": asdict(score)}
            for job, score in rows
        ],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return md_path, json_path


def build_workflow_reports(active: list[dict], applied: list[dict]) -> tuple[Path, Path]:
    reports_dir = config.OUTPUT.reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)
    shortlist_path = reports_dir / "shortlist.md"
    applied_path = reports_dir / "applied.md"

    shortlist_lines = [
        "# Application shortlist",
        "",
        "Unapplied strong/apply jobs and borderline jobs scoring at least 60.",
        "Tell me `Applied: <job URL>` or `Dismissed: <job URL>` to remove one.",
        "",
    ]
    _workflow_rows(shortlist_lines, active, date_label=None)
    shortlist_path.write_text("\n".join(shortlist_lines))

    applied_lines = [
        "# Application history",
        "",
        "Complete application ledger, including applications, interviews, offers, rejections, and withdrawals.",
        "",
    ]
    _workflow_rows(applied_lines, applied, date_label="Applied")
    applied_path.write_text("\n".join(applied_lines))
    return shortlist_path, applied_path


def _workflow_rows(lines: list[str], rows: list[dict], date_label: str | None) -> None:
    if not rows:
        lines.append("No jobs yet.")
        return
    for rank, row in enumerate(rows, start=1):
        title = str(row.get("title") or "(no title)").strip()
        company = str(row.get("company") or "").strip()
        location = str(row.get("location") or "").strip()
        lines.extend([
            f"## {rank}. {title} — {company}",
            "",
            f"**{row.get('decision', '')}** • score **{row.get('score', 0)}/100** • "
            f"{row.get('track', '')} • {location}",
            "",
            str(row.get("job_url") or ""),
            "",
        ])

        # Keep the shortlist self-contained by carrying over the same
        # evaluation details shown in the daily report. Evaluation lists are
        # stored as JSON text in SQLite, while callers/tests may pass lists.
        reason = str(row.get("reason") or "").strip()
        if reason:
            lines.extend([reason, ""])
        _bullets(lines, "Strengths", _list_value(row.get("strengths")))
        _bullets(lines, "Gaps", _list_value(row.get("gaps")))
        _bullets(lines, "Hard blockers", _list_value(row.get("hard_blockers")))
        _assessment(
            lines,
            "German",
            str(row.get("german_status") or "unknown"),
            str(row.get("german_evidence") or "").strip(),
        )
        _assessment(
            lines,
            "Hours",
            str(row.get("hours_status") or "unknown"),
            str(row.get("hours_evidence") or "").strip(),
        )
        _assessment(
            lines,
            "Experience",
            str(row.get("experience_status") or "unknown"),
            str(row.get("experience_evidence") or "").strip(),
        )
        if date_label:
            status = str(row.get("workflow_status") or "applied").strip().lower()
            label = _status_label(status)
            lines.append(f"Current status: **{label}**")
            lines.append(f"{label}: {_date(row.get('workflow_updated_at'))}")
            events = row.get("workflow_events") or []
            if events:
                lines.extend(["", "**Timeline:**"])
                for event in events:
                    event_status = _status_label(str(event.get("status") or ""))
                    event_line = f"- {_date(event.get('occurred_at'))} — {event_status}"
                    event_notes = str(event.get("notes") or "").strip()
                    if event_notes:
                        event_line += f" — {event_notes}"
                    lines.append(event_line)
        else:
            lines.append(f"First seen: {_date(row.get('first_seen'))} • Last seen: {_date(row.get('last_seen'))}")
        notes = str(row.get("workflow_notes") or "").strip()
        if notes:
            lines.append(f"Notes: {notes}")
        lines.append("")


def _list_value(value: object) -> list[str]:
    """Normalize evaluation list fields from SQLite JSON or Python lists."""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return [item.strip() for item in text.splitlines() if item.strip()]
    if isinstance(parsed, list):
        return [str(item).strip() for item in parsed if str(item).strip()]
    return [text]


def _date(value: object) -> str:
    text = str(value or "")
    return text[:10] if text else "unknown"


def _status_label(status: str) -> str:
    return {
        "applied": "Applied",
        "interviewing": "Interviewing",
        "offer": "Offer",
        "rejected": "Rejected",
        "withdrawn": "Withdrawn",
        "dismissed": "Dismissed",
    }.get(status, status.replace("_", " ").title() or "Unknown")


def _bullets(lines: list[str], heading: str, items: list[str]) -> None:
    if not items:
        return
    lines.extend([f"**{heading}:**"])
    lines.extend(f"- {item}" for item in items)
    lines.append("")


def _assessment(lines: list[str], heading: str, status: str, evidence: str) -> None:
    lines.append(f"**{heading}:** {status}")
    if evidence:
        lines.append(f"> {evidence}")
    lines.append("")


def _json_safe(job: dict) -> dict:
    result = {}
    for key, value in job.items():
        if hasattr(value, "isoformat"):
            result[key] = value.isoformat()
        elif pd.isna(value):
            result[key] = None
        else:
            result[key] = value
    return result


__all__ = ["build_report", "build_workflow_reports"]
