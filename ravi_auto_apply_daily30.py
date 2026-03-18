import argparse
import csv
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, List
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "output"
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "ravi_daily30_config.json"

LOGGER = logging.getLogger("ravi_daily30")


GREENHOUSE_BOARDS = [
    "openai",
    "anthropic",
    "databricks",
    "scaleai",
    "runway",
    "perplexityai",
    "notion",
    "figma",
    "ramp",
    "coinbase",
    "cloudflare",
    "hubspot",
    "wayfair",
    "snyk",
    "cerebras",
    "gleanwork",
    "turing",
    "pigment",
]

LEVER_COMPANIES = [
    "huggingface",
    "pinecone",
    "vercel",
    "sourcegraph",
    "airbyte",
    "mistralai",
    "shieldai",
    "modal",
    "togetherai",
    "redpanda-data",
]

PRIORITY_COMPANIES = {
    "openai": 9,
    "anthropic": 9,
    "databricks": 8,
    "huggingface": 8,
    "pinecone": 8,
    "scaleai": 7,
    "perplexityai": 7,
    "runway": 7,
    "modal": 7,
    "togetherai": 7,
    "hubspot": 7,
    "wayfair": 7,
    "cloudflare": 6,
    "sourcegraph": 6,
    "coinbase": 6,
    "pigment": 6,
}

TITLE_KEYWORDS = [
    "ai engineer",
    "senior ai engineer",
    "staff ai engineer",
    "principal ai engineer",
    "machine learning engineer",
    "senior machine learning engineer",
    "ml engineer",
    "llm engineer",
    "genai engineer",
    "generative ai",
    "rag engineer",
    "ai platform engineer",
    "applied ai",
    "backend engineer",
    "staff backend engineer",
    "principal backend engineer",
    "software engineer, ai",
    "software engineer ai",
    "agentic ai",
    "search",
    "retrieval",
    "knowledge graph",
    "platform engineer",
]

EXCLUDE_TITLE_KEYWORDS = [
    "intern",
    "student",
    "director",
    "manager",
    "recruiter",
    "designer",
    "product manager",
    "sales",
]

LOCATION_KEYWORDS = [
    "remote",
    "boston",
    "cambridge",
    "somerville",
    "massachusetts",
    "hybrid",
    "united states",
    "usa",
]

DEFAULT_CONFIG = {
    "greenhouse_boards": GREENHOUSE_BOARDS,
    "lever_companies": LEVER_COMPANIES,
    "priority_companies": PRIORITY_COMPANIES,
    "title_keywords": TITLE_KEYWORDS,
    "exclude_title_keywords": EXCLUDE_TITLE_KEYWORDS,
    "location_keywords": LOCATION_KEYWORDS,
}


@dataclass
class JobRow:
    source: str
    company: str
    title: str
    location: str
    url: str
    description: str
    fit_score: int = 0
    fit_reason: str = ""


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "")


def short_domain(url: str) -> str:
    try:
        return urlparse(url).netloc
    except Exception:
        return ""


def company_bonus(company: str) -> int:
    return PRIORITY_COMPANIES.get(normalize(company), 0)


def title_match(title: str) -> bool:
    normalized = normalize(title)
    if any(bad in normalized for bad in EXCLUDE_TITLE_KEYWORDS):
        return False
    return any(keyword in normalized for keyword in TITLE_KEYWORDS)


def location_match(location: str, description: str) -> bool:
    combined = normalize(f"{location} {description}")
    return any(keyword in combined for keyword in LOCATION_KEYWORDS)


def fit_score(title: str, description: str, location: str, company: str) -> int:
    normalized_title = normalize(title)
    normalized_description = normalize(description)
    normalized_location = normalize(location)
    score = 0

    if any(keyword in normalized_title for keyword in ("senior", "staff", "principal")):
        score += 4
    if any(keyword in normalized_title for keyword in ("ai", "ml", "machine learning", "llm", "genai", "applied ai", "rag")):
        score += 7
    if any(keyword in normalized_title for keyword in ("backend", "platform", "search", "retrieval")):
        score += 4

    if any(keyword in normalized_description for keyword in ("java", "spring", "microservices")):
        score += 6
    if any(keyword in normalized_description for keyword in ("python", "llm", "rag", "retrieval", "vector", "embedding")):
        score += 6
    if any(keyword in normalized_description for keyword in ("distributed systems", "platform", "postgres", "redis", "sql", "data pipelines")):
        score += 4

    if "remote" in normalized_location:
        score += 3
    if any(keyword in normalized_location for keyword in ("boston", "cambridge", "somerville", "massachusetts", "hybrid")):
        score += 3

    return score + company_bonus(company)


def fit_reason(title: str, description: str, location: str) -> str:
    normalized_title = normalize(title)
    normalized_description = normalize(description)
    normalized_location = normalize(location)
    reasons: List[str] = []

    if any(keyword in normalized_title for keyword in ("ai", "ml", "llm", "genai", "rag")):
        reasons.append("AI/GenAI role match")
    if any(keyword in normalized_description for keyword in ("java", "spring", "microservices")):
        reasons.append("Java + microservices fit")
    if any(keyword in normalized_description for keyword in ("retrieval", "rag", "vector", "embedding")):
        reasons.append("RAG / vector-search fit")
    if any(keyword in normalized_description for keyword in ("distributed systems", "platform", "postgres", "redis", "sql")):
        reasons.append("platform + data systems fit")
    if any(keyword in normalized_location for keyword in ("remote", "boston", "cambridge", "massachusetts", "hybrid")):
        reasons.append("location fit")

    return "; ".join(reasons[:3]) or "general backend / AI fit"


def bucket(score: int) -> str:
    if score >= 20:
        return "High Priority"
    if score >= 14:
        return "Medium Priority"
    return "Stretch"


def build_session() -> requests.Session:
    retry = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "ravi-daily30-job-generator/1.0",
            "Accept": "application/json,text/plain,*/*",
        }
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def fetch_json(session: requests.Session, url: str) -> Any:
    response = session.get(url, timeout=20)
    response.raise_for_status()
    return response.json()


def fetch_greenhouse_jobs(session: requests.Session, board_token: str) -> List[JobRow]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    try:
        payload = fetch_json(session, url)
    except Exception as exc:
        LOGGER.warning("Greenhouse fetch failed for %s: %s", board_token, exc)
        return []

    rows: List[JobRow] = []
    for job in payload.get("jobs", []):
        title = job.get("title", "")
        location = (job.get("location") or {}).get("name", "")
        description = strip_html(job.get("content", ""))
        absolute_url = job.get("absolute_url", "")

        if not title_match(title):
            continue
        if not location_match(location, description):
            continue

        rows.append(
            JobRow(
                source="Greenhouse",
                company=board_token,
                title=title,
                location=location,
                url=absolute_url,
                description=description,
            )
        )
    return rows


def fetch_lever_jobs(session: requests.Session, company: str) -> List[JobRow]:
    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
    try:
        payload = fetch_json(session, url)
    except Exception as exc:
        LOGGER.warning("Lever fetch failed for %s: %s", company, exc)
        return []

    rows: List[JobRow] = []
    for job in payload:
        title = job.get("text", "")
        categories = job.get("categories") or {}
        location = categories.get("location", "")
        workplace_type = categories.get("workplaceType", "")
        combined_location = f"{location} {workplace_type}".strip()
        description = job.get("descriptionPlain", "") or ""
        hosted_url = job.get("hostedUrl", "")

        if not title_match(title):
            continue
        if not location_match(combined_location, description):
            continue

        rows.append(
            JobRow(
                source="Lever",
                company=company,
                title=title,
                location=combined_location,
                url=hosted_url,
                description=description,
            )
        )
    return rows


def dedupe_and_rank(rows: Iterable[JobRow]) -> List[JobRow]:
    deduped: List[JobRow] = []
    seen: set[tuple[str, str, str]] = set()

    for row in rows:
        key = (normalize(row.company), normalize(row.title), normalize(row.url))
        if key in seen:
            continue

        seen.add(key)
        row.fit_score = fit_score(row.title, row.description, row.location, row.company)
        row.fit_reason = fit_reason(row.title, row.description, row.location)
        deduped.append(row)

    deduped.sort(key=lambda item: (-item.fit_score, normalize(item.company), normalize(item.title)))
    return deduped


def collect_live_jobs(session: requests.Session) -> List[JobRow]:
    rows: List[JobRow] = []

    for board in GREENHOUSE_BOARDS:
        board_rows = fetch_greenhouse_jobs(session, board)
        LOGGER.info("Greenhouse %-12s -> %d matches", board, len(board_rows))
        rows.extend(board_rows)

    for company in LEVER_COMPANIES:
        company_rows = fetch_lever_jobs(session, company)
        LOGGER.info("Lever      %-12s -> %d matches", company, len(company_rows))
        rows.extend(company_rows)

    return dedupe_and_rank(rows)


def dated_output_dir(base_output_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d")
    return base_output_dir / stamp


def latest_output_dir(base_output_dir: Path) -> Path:
    return base_output_dir / "latest"


def save_outputs(rows: List[JobRow], output_dir: Path, top_n: int) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    top_jobs = rows[:top_n]

    csv_path = output_dir / "ravi_daily_top30_jobs.csv"
    txt_path = output_dir / "ravi_daily_top30_jobs.txt"
    json_path = output_dir / "ravi_daily_top30_jobs.json"

    fieldnames = [
        "priority_bucket",
        "fit_score",
        "company",
        "title",
        "location",
        "source",
        "domain",
        "fit_reason",
        "url",
    ]

    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in top_jobs:
            writer.writerow(
                {
                    "priority_bucket": bucket(row.fit_score),
                    "fit_score": row.fit_score,
                    "company": row.company,
                    "title": row.title,
                    "location": row.location,
                    "source": row.source,
                    "domain": short_domain(row.url),
                    "fit_reason": row.fit_reason,
                    "url": row.url,
                }
            )

    with txt_path.open("w", encoding="utf-8") as handle:
        handle.write("Ravi Daily Top AI / Backend Job Targets\n")
        handle.write("=" * 60 + "\n")
        handle.write(f"Generated: {datetime.now(timezone.utc).isoformat()}\n")
        handle.write(f"Total matches: {len(rows)} | Saved: {len(top_jobs)}\n\n")

        if not top_jobs:
            handle.write("No matching jobs were found today.\n")
        else:
            for index, row in enumerate(top_jobs, start=1):
                handle.write(f"{index:02d}. {row.company} | {row.title}\n")
                handle.write(f"    Score: {row.fit_score} | {bucket(row.fit_score)}\n")
                handle.write(f"    Location: {row.location}\n")
                handle.write(f"    Source: {row.source} | {short_domain(row.url)}\n")
                handle.write(f"    Why it fits: {row.fit_reason}\n")
                handle.write(f"    Apply: {row.url}\n\n")

    with json_path.open("w", encoding="utf-8") as handle:
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_matches": len(rows),
            "saved_matches": len(top_jobs),
            "jobs": [
                {
                    **asdict(row),
                    "priority_bucket": bucket(row.fit_score),
                    "domain": short_domain(row.url),
                }
                for row in top_jobs
            ],
        }
        json.dump(payload, handle, indent=2)

    return {"csv": csv_path, "txt": txt_path, "json": json_path}


def mirror_latest_outputs(outputs: dict[str, Path], latest_dir: Path) -> dict[str, Path]:
    latest_dir.mkdir(parents=True, exist_ok=True)
    mirrored: dict[str, Path] = {}
    for key, source_path in outputs.items():
        destination = latest_dir / source_path.name
        shutil.copy2(source_path, destination)
        mirrored[key] = destination
    return mirrored


def print_summary(rows: List[JobRow], top_n: int) -> None:
    top_jobs = rows[:top_n]
    print(f"Found {len(rows)} matching live jobs.")
    print(f"Saved top {len(top_jobs)} jobs for today.\n")

    if not top_jobs:
        print("No jobs matched the current filters.")
        return

    for index, row in enumerate(top_jobs[:10], start=1):
        print(f"{index:02d}. [{row.fit_score}] {row.company} | {row.title} | {row.location}")
        print(f"    {row.fit_reason}")
        print(f"    {row.url}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate Ravi's daily top AI/backend job shortlist.")
    parser.add_argument("--top", type=int, default=30, help="number of jobs to save (default: 30)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"directory for output files (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"config file path (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument("--verbose", action="store_true", help="enable detailed logging")
    parser.add_argument("--no-open", action="store_true", help="do not auto-open the latest CSV after the run")
    return parser.parse_args()


def configure_logging(verbose: bool) -> None:
    level = logging.INFO if verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")


def load_config(config_path: Path) -> None:
    if not config_path.exists():
        config_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        LOGGER.info("Created default config at %s", config_path)

    with config_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    globals_to_update = {
        "GREENHOUSE_BOARDS": payload.get("greenhouse_boards", GREENHOUSE_BOARDS),
        "LEVER_COMPANIES": payload.get("lever_companies", LEVER_COMPANIES),
        "PRIORITY_COMPANIES": payload.get("priority_companies", PRIORITY_COMPANIES),
        "TITLE_KEYWORDS": payload.get("title_keywords", TITLE_KEYWORDS),
        "EXCLUDE_TITLE_KEYWORDS": payload.get("exclude_title_keywords", EXCLUDE_TITLE_KEYWORDS),
        "LOCATION_KEYWORDS": payload.get("location_keywords", LOCATION_KEYWORDS),
    }

    for name, value in globals_to_update.items():
        globals()[name] = value


def maybe_open_file(path: Path, should_open: bool) -> None:
    if not should_open:
        return

    try:
        if os.name == "nt":
            os.startfile(str(path))
            return
    except Exception as exc:
        LOGGER.warning("Could not auto-open %s: %s", path, exc)


def main() -> int:
    args = parse_args()
    configure_logging(args.verbose)

    if args.top <= 0:
        raise SystemExit("--top must be greater than zero")

    load_config(args.config.resolve())
    session = build_session()
    rows = collect_live_jobs(session)
    base_output_dir = args.output_dir.resolve()
    outputs = save_outputs(rows, dated_output_dir(base_output_dir), args.top)
    latest_outputs = mirror_latest_outputs(outputs, latest_output_dir(base_output_dir))
    print_summary(rows, args.top)

    print("\nFiles created:")
    for path in outputs.values():
        print(path)
    print("\nLatest copies:")
    for path in latest_outputs.values():
        print(path)

    maybe_open_file(latest_outputs["csv"], should_open=not args.no_open)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
