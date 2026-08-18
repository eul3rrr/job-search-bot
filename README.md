# Job Search Bot

A Python pipeline that scrapes recent job listings, applies conservative title
filters, deduplicates results in SQLite, scores complete job descriptions with
an LLM, and produces daily and persistent workflow reports.

It never applies to jobs automatically. Applications and status changes remain
under the user's control.

## What it does

```text
LinkedIn + Indeed
       ↓
normalize → deduplicate → deterministic title filter
       ↓
LLM fit scoring through Hermes Agent
       ↓
daily report + shortlist + append-only application timeline
```

Key behavior:

- Scrapes LinkedIn and Indeed using `python-jobspy`.
- Fetches full LinkedIn descriptions before scoring.
- Deduplicates by canonical URL and normalized listing identity.
- Scores only previously unevaluated jobs.
- Preserves application events such as applied, interviewing, offer,
  rejected, withdrawn, and dismissed.
- Stores local state and reports outside version control.

## Privacy

The repository contains no CV, contact details, candidate profile, job history,
SQLite state, or generated reports.

Your real profile belongs in `candidate.md`, which is gitignored. Start from the
safe template:

```bash
cp candidate.example.md candidate.md
```

Alternatively, keep the profile anywhere on your machine:

```bash
export JOB_SEARCH_CANDIDATE_PROFILE=/absolute/path/to/candidate.md
```

Do not commit your profile, `.env` files, databases, reports, or CV documents.

## Requirements

- Python 3.11 or newer
- Git
- [Hermes Agent](https://hermes-agent.nousresearch.com/docs) installed and
  authenticated with a model provider

The default scorer invokes:

```text
hermes --provider openai-codex --model gpt-5.6-sol
```

Change `SCORER_PROVIDER` and `SCORER_MODEL` in `job_search/config.py` if your
Hermes setup uses another provider or model.

## Setup

```bash
git clone https://github.com/YOUR_USERNAME/job-search-bot.git
cd job-search-bot
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
cp candidate.example.md candidate.md
```

Edit these files before the first real run:

- `candidate.md`: your private, truthful candidate profile and constraints.
- `job_search/config.py`: search queries, locations, boards, age limit, title
  exclusions, model, and report thresholds.

## Run

Dry run without LLM scoring:

```bash
.venv/bin/python -m job_search.pipeline --dry-run
```

Score at most 20 new listings:

```bash
.venv/bin/python -m job_search.pipeline --limit 20
```

A limit is a bounded calibration sample. The remaining unevaluated listings
stay in SQLite and can be scored in a later run.

Run without a limit to process the full new queue:

```bash
.venv/bin/python -m job_search.pipeline
```

Generated local files:

```text
data/state.sqlite
reports/daily/YYYY-MM-DD.md
reports/daily/YYYY-MM-DD.json
reports/shortlist.md
reports/applied.md
```

## Track application status

Use the stable job URL rather than a report rank:

```bash
.venv/bin/python -m job_search.pipeline --applied 'JOB_URL' --notes 'Applied on company website'
.venv/bin/python -m job_search.pipeline --interviewing 'JOB_URL' --notes 'Technical interview scheduled'
.venv/bin/python -m job_search.pipeline --offer 'JOB_URL' --notes 'Offer details'
.venv/bin/python -m job_search.pipeline --rejected 'JOB_URL' --notes 'Rejection received'
.venv/bin/python -m job_search.pipeline --withdrawn 'JOB_URL' --notes 'Reason for withdrawal'
.venv/bin/python -m job_search.pipeline --dismissed 'JOB_URL' --notes 'Not pursuing'
```

Every transition is retained in the application timeline.

## Tests

```bash
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest -q
```

GitHub Actions runs the same suite on every push and pull request.

## Project layout

```text
job_search/
  config.py      search and scoring configuration
  scraper.py     JobSpy wrapper
  filters.py     conservative deterministic exclusions
  dedup.py       SQLite state and application event ledger
  scorer.py      Hermes-backed LLM scoring
  reporter.py    daily, shortlist, and application reports
  pipeline.py    CLI orchestrator
tests/           unit and integration-style tests
```

## Safety notes

- Review listings and generated recommendations yourself.
- The bot does not auto-apply.
- Job boards can rate-limit or change markup without notice.
- LLM scores are recommendations, not guarantees.
- Keep your candidate profile factual; the scorer is instructed not to invent
  qualifications.
