"""Job search automation pipeline.

Modules:
- config: static config (queries, locations, blacklist, models)
- scraper: jobspy wrapper, multi-board
- filters: dealbreaker word filter
- dedup: state DB for seen jobs
- scorer: LLM compatibility scoring (two models in parallel)
- reporter: build markdown + JSON report (cover letter drafts + CV tweaks)
- pipeline: orchestrator that ties everything together
"""

__version__ = "0.1.0"
