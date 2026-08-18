"""Quality-first job discovery and scoring orchestrator."""

from __future__ import annotations

import argparse
import logging
import time

import pandas as pd

from . import config, dedup, filters, reporter, scorer, scraper

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("pipeline")


def _row_to_dict(row: pd.Series) -> dict:
    output = {}
    for key, value in row.to_dict().items():
        if hasattr(value, "isoformat"):
            output[key] = value.isoformat()
        elif pd.isna(value):
            output[key] = None
        else:
            output[key] = value
    return output


def update_workflow(job_url: str, status: str, notes: str = "") -> dict:
    state = dedup.State()
    try:
        handlers = {
            "applied": state.mark_applied,
            "interviewing": state.mark_interviewing,
            "offer": state.mark_offer,
            "rejected": state.mark_rejected,
            "withdrawn": state.mark_withdrawn,
            "dismissed": state.mark_dismissed,
        }
        handler = handlers.get(status)
        if handler is None:
            raise ValueError(f"Unsupported workflow status: {status}")
        handler(job_url, notes)
        shortlist_path, applied_path = reporter.build_workflow_reports(
            state.active_opportunities(min_score=60),
            state.application_history(),
        )
        return {
            "shortlist_path": str(shortlist_path),
            "applied_path": str(applied_path),
        }
    finally:
        state.close()


def run(dry_run: bool = False, limit: int | None = None, max_score: int | None = None) -> dict:
    started = time.time()
    state = dedup.State()
    run_id = state.start_run()

    raw_df, scrape_stats = scraper.scrape_all()
    fetched = len(raw_df)
    if raw_df.empty:
        state.finish_run(run_id, 0, 0, 0, 0, 0, "No jobs returned")
        state.close()
        return {"stats": {"fetched": 0, "unique": 0, "eligible": 0, "scored": 0}}

    unique_df = dedup.deduplicate_listings(raw_df)
    kept_df, rejected_df = filters.apply_filter(unique_df)

    current_jobs: list[dict] = []
    candidates: list[dict] = []
    for _, row in kept_df.iterrows():
        job = _row_to_dict(row)
        site = str(job.get("site") or "")
        url = str(job.get("job_url") or "")
        if not url or not str(job.get("description") or "").strip():
            continue
        state.record_discovered(
            site=site,
            job_url=url,
            title=str(job.get("title") or ""),
            company=str(job.get("company") or ""),
            location=str(job.get("location") or ""),
            query=str(job.get("__query") or ""),
        )
        content_hash = dedup.State.content_hash(
            str(job.get("title") or ""),
            str(job.get("company") or ""),
            str(job.get("location") or ""),
        )
        job["__content_hash"] = content_hash
        current_jobs.append(job)
        if not state.is_evaluated(site, url, content_hash):
            candidates.append(job)

    # A cap limits this run only. Jobs beyond it remain discovered but unevaluated
    # and are therefore eligible for a later run.
    effective_limit = limit if limit is not None else max_score
    to_score = candidates[:effective_limit] if effective_limit is not None else candidates

    newly_scored = 0
    daily_jobs: list[dict] = []
    daily_scores: list[scorer.Score] = []
    scoring_failures: list[dict] = []
    if not dry_run:
        for job in to_score:
            try:
                evaluation = scorer.score_one(job)
                state.save_evaluation(
                    run_id,
                    str(job.get("site") or ""),
                    str(job.get("job_url") or ""),
                    str(job.get("__content_hash") or ""),
                    evaluation,
                )
                newly_scored += 1
                daily_jobs.append(job)
                daily_scores.append(evaluation)
            except Exception as exc:
                log.exception("Scoring failed for %s", job.get("job_url"))
                scoring_failures.append({"job_url": job.get("job_url"), "error": str(exc)})

    report_jobs: list[dict] = []
    scores: list[scorer.Score] = []
    for job in current_jobs:
        evaluation = state.get_evaluation(
            str(job.get("site") or ""),
            str(job.get("job_url") or ""),
            str(job.get("__content_hash") or ""),
        )
        if evaluation is not None:
            report_jobs.append(job)
            scores.append(evaluation)

    remaining = len(current_jobs) - len(scores)

    stats = {
        "fetched": fetched,
        "unique": len(unique_df),
        "eligible": len(kept_df),
        "rejected": len(rejected_df),
        "pending_evaluation": len(candidates),
        "newly_scored": newly_scored,
        "scored": len(scores),
        "remaining_unevaluated": remaining,
        "scoring_failed": len(scoring_failures),
        "scoring_failures": scoring_failures,
        "failed_pairs": scrape_stats.failed_pairs,
        "duration_s": round(time.time() - started, 1),
    }
    md_path, json_path = reporter.build_report(daily_jobs, daily_scores, stats)
    shortlist_path, applied_path = reporter.build_workflow_reports(
        state.active_opportunities(min_score=60),
        state.application_history(),
    )
    included = sum(1 for score in scores if score.decision in {"strong_apply", "apply"})
    state.finish_run(
        run_id,
        fetched=fetched,
        kept=len(kept_df),
        rejected=len(rejected_df),
        new_jobs=len(candidates),
        included=included,
        notes=f"md={md_path.name}",
    )
    state.close()
    return {
        "md_path": str(md_path),
        "json_path": str(json_path),
        "shortlist_path": str(shortlist_path),
        "applied_path": str(applied_path),
        "stats": stats,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    workflow = parser.add_mutually_exclusive_group()
    workflow.add_argument("--applied", metavar="JOB_URL")
    workflow.add_argument("--interviewing", metavar="JOB_URL")
    workflow.add_argument("--offer", metavar="JOB_URL")
    workflow.add_argument("--rejected", metavar="JOB_URL")
    workflow.add_argument("--withdrawn", metavar="JOB_URL")
    workflow.add_argument("--dismissed", metavar="JOB_URL")
    parser.add_argument("--notes", default="")
    args = parser.parse_args()
    workflow_values = {
        "applied": args.applied,
        "interviewing": args.interviewing,
        "offer": args.offer,
        "rejected": args.rejected,
        "withdrawn": args.withdrawn,
        "dismissed": args.dismissed,
    }
    selected = next(((status, url) for status, url in workflow_values.items() if url), None)
    if selected:
        status, job_url = selected
        result = update_workflow(
            job_url,
            status,
            args.notes,
        )
        print(f"Shortlist: {result['shortlist_path']}")
        print(f"Application history: {result['applied_path']}")
        return
    result = run(dry_run=args.dry_run, limit=args.limit)
    print(f"Report: {result.get('md_path', '')}")
    print(f"JSON: {result.get('json_path', '')}")
    print(f"Stats: {result.get('stats', {})}")


if __name__ == "__main__":
    main()
