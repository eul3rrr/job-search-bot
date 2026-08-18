"""Static configuration for the job-search pipeline.

Edit values here to change behaviour without touching code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"
CV_DIR = ROOT / "cv"
STATE_DB = DATA_DIR / "state.sqlite"

DATA_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Search inputs
# ---------------------------------------------------------------------------
# Two tracks: ML/AI and IT support. Both target Berlin working-student /
# entry-level roles. German + English terms are used because some listings
# are German-only.
SEARCH_QUERIES: list[str] = [
    # ML / AI / CV / data
    "machine learning working student",
    "werkstudent machine learning",
    "computer vision student",
    "data science werkstudent",
    "AI research assistant",
    "werkstudent deep learning",
    # IT support
    "IT support werkstudent",
    "IT helpdesk student",
    "working student IT",
    "tech support berlin",
]

LOCATIONS: list[str] = ["Berlin, Germany"]

# How many listings per (site, query, location) combo. Scrape is conservative
# because jobspy can rate-limit LinkedIn.
RESULTS_PER_QUERY = 15

# Jobspy boards. LinkedIn is the "mainstream" board — keep it. Indeed is
# decent. Glassdoor is broken (location-parsing bug in current jobspy),
# so we drop it. Other boards (zip_recruiter, bayt, naukri) lean non-EU
# and return mostly noise for Berlin.
SITES: list[str] = ["linkedin", "indeed"]

# Only jobs posted within the last N hours. USER.md constraint: 3 weeks.
HOURS_OLD = 72  # 3 days — expands to 504 if we want the full 3 weeks


# ---------------------------------------------------------------------------
# Dealbreaker filter (Step 1.5)
# ---------------------------------------------------------------------------
# Title-only exclusions. Descriptions are never deterministically rejected;
# gpt-5.6-sol evaluates their language, experience, and hours context.
TITLE_BLACKLIST: list[str] = [
    "senior", "sr.", "lead", "principal", "staff", "head ",
    "manager", "director", "vp", "chief", "executive",
    "architekt", "architect", "expert", "experte", "ausbildung",
    "duales studium", "doktorand", "doctoral", "phd",
]


# Scoring uses the active OpenAI-Codex OAuth account through a Hermes one-shot.
SCORER_MODEL = "gpt-5.6-sol"
SCORER_PROVIDER = "openai-codex"


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
@dataclass
class OutputConfig:
    reports_dir: Path = REPORTS_DIR
    # Highest-scoring N jobs get cover letters drafted.
    top_n_for_cover_letter: int = 5
    # Threshold above which a job is included in the daily digest.
    include_threshold: float = 0.55
    # Threshold above which to bold/flag as "Strong match".
    strong_match_threshold: float = 0.75


OUTPUT = OutputConfig()


# ---------------------------------------------------------------------------
# Candidate profile
# ---------------------------------------------------------------------------
DEFAULT_CANDIDATE_PROFILE = ROOT / "candidate.md"


def load_candidate_profile() -> str:
    """Load the private candidate profile used by the scorer.

    Set JOB_SEARCH_CANDIDATE_PROFILE to use a file outside the repository.
    The default candidate.md is gitignored; copy candidate.example.md to create it.
    """
    profile_path = Path(
        os.environ.get("JOB_SEARCH_CANDIDATE_PROFILE", DEFAULT_CANDIDATE_PROFILE)
    ).expanduser()
    if not profile_path.is_file():
        raise RuntimeError(
            f"Candidate profile not found: {profile_path}. "
            "Copy candidate.example.md to candidate.md or set "
            "JOB_SEARCH_CANDIDATE_PROFILE."
        )
    return profile_path.read_text(encoding="utf-8").strip()
