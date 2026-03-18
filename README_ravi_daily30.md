# Ravi daily top-30 job list generator

This script builds a **daily shortlist of live jobs** for Ravi's profile by pulling openings from curated **Greenhouse** and **Lever** boards, filtering for:

- remote AI / GenAI / LLM / RAG jobs
- Boston / Cambridge / Massachusetts hybrid AI/backend jobs
- companies that fit Ravi's AI + Java + backend background

It ranks the matches, then writes the best results to CSV, TXT, and JSON files.

## Features

- live Greenhouse + Lever job collection
- automatic retry handling for flaky requests
- filtering by title + location
- fit scoring for AI, Java, backend, microservices, RAG, retrieval, PostgreSQL, Redis, and platform work
- deduping before ranking
- configurable top-N output
- output folder resolved relative to the script, not the shell working directory
- CSV, TXT, and JSON output for easy review or automation

## Requirements

- Python 3.10+
- `requests`

## Install

```bash
pip install requests
```

## Run

Default run:

```bash
python ravi_auto_apply_daily30.py
```

Verbose logging:

```bash
python ravi_auto_apply_daily30.py --verbose
```

Save a different number of jobs:

```bash
python ravi_auto_apply_daily30.py --top 50
```

Write outputs to a custom directory:

```bash
python ravi_auto_apply_daily30.py --output-dir C:\\temp\\ravi_jobs
```

## GitHub Actions

This script is ready to run in GitHub Actions as a daily scheduled job.

Standalone repo layout:

```text
repo-root/
  .github/
    workflows/
      ravi_daily_job_scan.yml
  ravi_auto_apply_daily30.py
  README_ravi_daily30.md
  requirements.txt
  ravi_daily30_config.json
```

The included workflow:

- runs once per day on a schedule
- can also be started manually with `workflow_dispatch`
- installs dependencies
- runs the script with `--no-open`
- uploads the latest CSV, TXT, and JSON files as downloadable workflow artifacts

Important:

- GitHub Actions does not write files to your local machine automatically.
- Instead, download the generated artifacts from the workflow run page.
- If you later want email delivery, Google Drive upload, or automatic commits back to the repo, those can be added next.

Quick setup:

1. Create a new GitHub repository.
2. Put the contents of this folder at the repo root.
3. Commit and push.
4. Go to the repo `Actions` tab.
5. Enable workflows if GitHub asks.
6. Run `Ravi Daily Job Scan` once with `Run workflow`.
7. Download the `ravi-daily-job-shortlist` artifact from the workflow run.

## Output files

By default, the script writes into:

```text
output/
```

Files created:

- `ravi_daily_top30_jobs.csv`
- `ravi_daily_top30_jobs.txt`
- `ravi_daily_top30_jobs.json`

## Output columns

The CSV includes:

- `priority_bucket`
- `fit_score`
- `company`
- `title`
- `location`
- `source`
- `domain`
- `fit_reason`
- `url`

## Priority buckets

- `High Priority`: score >= 20
- `Medium Priority`: score >= 14
- `Stretch`: everything else

## Notes

- The script only returns jobs that match both title and location filters.
- If a company board is down or temporarily rate-limited, the script skips it and continues.
- If no jobs match, the script still creates output files with a clean empty-result summary.

## What changed vs the earlier version

- added retry handling and better request defaults
- made output paths reliable regardless of where the command is launched
- added CLI flags for `--top`, `--output-dir`, and `--verbose`
- added JSON output for future automation
- improved deduping and structured ranking
- improved empty-result behavior and run summaries
