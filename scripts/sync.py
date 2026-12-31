#!/usr/bin/env python3
"""Fetch public OpenRouter statistics JSON files and archive weekly snapshots."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
HISTORY_DIR = DATA_DIR / "history"

REQUEST_INTERVAL_SECONDS = 2
CATEGORY_REQUEST_INTERVAL_SECONDS = 1.5
REQUEST_TIMEOUT_SECONDS = 60

ENDPOINTS: list[dict[str, Any]] = [
    {
        "filename": "models.json",
        "url": "https://openrouter.ai/api/v1/models",
        "auth": False,
        "required": True,
    },
    {
        "filename": "rankings_daily.json",
        "url": "https://openrouter.ai/api/v1/datasets/rankings-daily",
        "auth": True,
        "required": True,
    },
    {
        "filename": "rankings_weekly.json",
        "url": "https://openrouter.ai/api/v1/datasets/rankings-daily?period=week",
        "auth": True,
        "required": True,
    },
    {
        "filename": "app_rankings_popular.json",
        "url": "https://openrouter.ai/api/v1/datasets/app-rankings?sort=popular",
        "auth": True,
        "required": True,
    },
    {
        "filename": "session_cost.json",
        "url": "https://openrouter.ai/api/v1/datasets/session-cost",
        "auth": True,
        "required": True,
    },
    {
        "filename": "rankings_programming.json",
        "url": "https://openrouter.ai/api/v1/datasets/rankings-daily?period=week&category=programming",
        "auth": True,
        "required": False,
    },
    {
        "filename": "app_rankings_trending.json",
        "url": "https://openrouter.ai/api/v1/datasets/app-rankings?sort=trending",
        "auth": True,
        "required": False,
    },
    {
        "filename": "app_rankings_coding.json",
        "url": "https://openrouter.ai/api/v1/datasets/app-rankings?category=coding",
        "auth": True,
        "required": False,
    },
    {
        "filename": "app_rankings_cli.json",
        "url": "https://openrouter.ai/api/v1/datasets/app-rankings?subcategory=cli-agent",
        "auth": True,
        "required": False,
    },
]

TASK_CLASSIFICATION_URL = "https://openrouter.ai/api/v1/classifications/task?window=7d"

TASK_CATEGORY_SLUGS = (
    "programming",
    "roleplay",
    "technology",
    "science",
    "marketing",
    "translation",
    "finance",
    "legal",
    "health",
    "trivia",
    "academia",
)

WEEKLY_ARCHIVE_FILES = (
    "rankings_weekly.json",
    "app_rankings_popular.json",
    "session_cost.json",
    "task_categories_weekly.json",
)


def sanitize_text(text: str, secret: str) -> str:
    """Remove any secret token or Bearer credential from error/log strings."""
    cleaned = text
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._\-]+", "Bearer [REDACTED]", cleaned)
    cleaned = re.sub(r"sk-or-[A-Za-z0-9._\-]+", "[REDACTED]", cleaned)
    return cleaned


def fetch_json(url: str, api_key: str, use_auth: bool) -> tuple[bool, int | None, bytes, Any, str | None]:
    """Fetch URL and validate that response body is valid JSON."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "openrouter-stats-mirror/1.0",
    }
    if use_auth:
        if not api_key:
            return False, None, b"", None, "Missing OPENROUTER_API_KEY environment variable"
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            status_code = resp.getcode()
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        err_msg = sanitize_text(f"HTTP {exc.code}: {exc.reason}", api_key)
        return False, exc.code, b"", None, err_msg
    except urllib.error.URLError as exc:
        err_msg = sanitize_text(f"URL error: {exc.reason}", api_key)
        return False, None, b"", None, err_msg
    except Exception as exc:  # noqa: BLE001
        err_msg = sanitize_text(f"Unexpected error: {exc}", api_key)
        return False, None, b"", None, err_msg

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        err_msg = sanitize_text(f"Invalid JSON payload: {exc}", api_key)
        return False, status_code, b"", None, err_msg

    return True, status_code, raw, parsed, None


def _sum_tokens_by_date(dataset: dict[str, Any]) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for row in dataset.get("data", []):
        date_str = row.get("date")
        tokens = row.get("total_tokens")
        if date_str and tokens is not None:
            totals[str(date_str)] += int(tokens)
    return dict(totals)


def _find_latest_completed_week(dates: list[str], end_date_str: str | None) -> str | None:
    if not dates:
        return None
    sorted_dates = sorted(dates)
    if end_date_str:
        try:
            end_date = dt.date.fromisoformat(end_date_str[:10])
            completed = [
                d for d in sorted_dates
                if dt.date.fromisoformat(d[:10]) + dt.timedelta(days=6) <= end_date
            ]
            if completed:
                return completed[-1]
        except ValueError:
            pass
    return sorted_dates[-2] if len(sorted_dates) >= 2 else sorted_dates[-1]


def sync_task_categories_weekly(
    api_key: str,
    rankings_weekly_parsed: dict[str, Any] | None,
    rankings_programming_parsed: dict[str, Any] | None,
    synced_at_utc: str,
) -> tuple[bool, dict[str, Any]]:
    """Collect weekly task category share via official classifications endpoint or category fallback."""
    target_path = DATA_DIR / "task_categories_weekly.json"

    # Priority 1: Official task classification endpoint
    time.sleep(REQUEST_INTERVAL_SECONDS)
    ok, http_status, raw, parsed, error = fetch_json(TASK_CLASSIFICATION_URL, api_key, use_auth=True)
    if ok and isinstance(parsed, dict) and parsed.get("data"):
        target_path.write_bytes(raw)
        print(f"[OK] task_categories_weekly.json via classifications/task ({len(raw)} bytes, HTTP {http_status})")
        return True, {
            "ok": True,
            "bytes": len(raw),
            "http_status": http_status,
            "required": True,
            "source": "classifications/task?window=7d",
        }

    print(
        f"[INFO] classifications/task unavailable (HTTP {http_status}: {error}); "
        "falling back to rankings-daily category aggregation",
        file=sys.stderr,
    )

    # Fallback Method 2: Aggregate rankings-daily?period=week&category=<slug>
    if not isinstance(rankings_weekly_parsed, dict):
        err_msg = "rankings_weekly.json unavailable for category fallback aggregation"
        return False, {
            "ok": False,
            "bytes": 0,
            "http_status": http_status,
            "required": True,
            "source": "rankings-daily-categories-fallback",
            "error": err_msg,
        }

    overall_by_date = _sum_tokens_by_date(rankings_weekly_parsed)
    weekly_meta = rankings_weekly_parsed.get("meta") or {}
    end_date_str = weekly_meta.get("end_date")

    category_by_date: dict[str, dict[str, int]] = {}
    category_fetch_status: dict[str, dict[str, Any]] = {}

    for slug in TASK_CATEGORY_SLUGS:
        if slug == "programming" and isinstance(rankings_programming_parsed, dict):
            category_by_date[slug] = _sum_tokens_by_date(rankings_programming_parsed)
            category_fetch_status[slug] = {"ok": True, "http_status": 200, "reused": True}
            continue

        time.sleep(CATEGORY_REQUEST_INTERVAL_SECONDS)
        cat_url = f"https://openrouter.ai/api/v1/datasets/rankings-daily?period=week&category={slug}"
        c_ok, c_status, _, c_parsed, c_err = fetch_json(cat_url, api_key, use_auth=True)
        if c_ok and isinstance(c_parsed, dict):
            category_by_date[slug] = _sum_tokens_by_date(c_parsed)
            category_fetch_status[slug] = {"ok": True, "http_status": c_status}
            print(f"[OK] category={slug} (HTTP {c_status})")
        else:
            category_fetch_status[slug] = {
                "ok": False,
                "http_status": c_status,
                "error": sanitize_text(c_err or "fetch failed", api_key),
            }
            print(f"[SKIP] category={slug} (HTTP {c_status}): {c_err}", file=sys.stderr)

    if not category_by_date:
        return False, {
            "ok": False,
            "bytes": 0,
            "http_status": None,
            "required": True,
            "source": "rankings-daily-categories-fallback",
            "error": "No valid category datasets could be fetched",
        }

    all_dates = sorted(set(overall_by_date.keys()) | {d for m in category_by_date.values() for d in m})
    latest_completed_week = _find_latest_completed_week(all_dates, end_date_str)

    weekly_series: list[dict[str, Any]] = []
    for d in all_dates:
        overall_tokens = overall_by_date.get(d, 0)
        cat_tokens = {slug: totals.get(d, 0) for slug, totals in category_by_date.items()}
        categorized_sum = sum(cat_tokens.values())
        unclassified_tokens = max(0, overall_tokens - categorized_sum)
        denom_with_other = overall_tokens if overall_tokens >= categorized_sum and overall_tokens > 0 else categorized_sum

        categories_breakdown: list[dict[str, Any]] = []
        for slug, tok in sorted(cat_tokens.items(), key=lambda kv: kv[1], reverse=True):
            share_overall = round((tok / denom_with_other) * 100, 4) if denom_with_other > 0 else 0.0
            share_categorized = round((tok / categorized_sum) * 100, 4) if categorized_sum > 0 else 0.0
            categories_breakdown.append({
                "category": slug,
                "total_tokens": tok,
                "share_pct": share_overall,
                "share_pct_of_categorized": share_categorized,
            })

        other_share = round((unclassified_tokens / denom_with_other) * 100, 4) if denom_with_other > 0 else 0.0
        categories_breakdown.append({
            "category": "unclassified_or_other",
            "total_tokens": unclassified_tokens,
            "share_pct": other_share,
            "share_pct_of_categorized": None,
        })

        weekly_series.append({
            "date": d,
            "is_latest_completed_week": d == latest_completed_week,
            "overall_total_tokens": overall_tokens,
            "categorized_total_tokens": categorized_sum,
            "unclassified_or_other_tokens": unclassified_tokens,
            "categories": categories_breakdown,
        })

    latest_completed_entry = next(
        (w for w in weekly_series if w["date"] == latest_completed_week),
        weekly_series[-1] if weekly_series else None,
    )

    aggregated = {
        "meta": {
            "source_method": "rankings_daily_category_aggregation",
            "synced_at_utc": synced_at_utc,
            "rankings_weekly_meta": weekly_meta,
            "latest_completed_week": latest_completed_week,
            "categories_queried": list(TASK_CATEGORY_SLUGS),
            "categories_succeeded": sorted(category_by_date.keys()),
            "category_fetch_status": category_fetch_status,
            "classifications_task_http_status": http_status,
        },
        "latest_completed_week": latest_completed_entry,
        "weekly_series": weekly_series,
    }

    encoded = sanitize_text(json.dumps(aggregated, ensure_ascii=False, indent=2) + "\n", api_key).encode("utf-8")
    target_path.write_bytes(encoded)
    print(f"[OK] task_categories_weekly.json via category fallback ({len(encoded)} bytes, {len(category_by_date)} categories)")
    return True, {
        "ok": True,
        "bytes": len(encoded),
        "http_status": 200,
        "required": True,
        "source": "rankings-daily-categories-fallback",
        "categories_succeeded": len(category_by_date),
    }


def main() -> int:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    now_utc = dt.datetime.now(dt.timezone.utc)
    synced_at_utc = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    today_utc = now_utc.strftime("%Y-%m-%d")
    is_monday_utc = now_utc.weekday() == 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict[str, Any]] = {}
    parsed_cache: dict[str, Any] = {}
    required_failures: list[str] = []

    for idx, endpoint in enumerate(ENDPOINTS):
        if idx > 0:
            time.sleep(REQUEST_INTERVAL_SECONDS)

        filename = endpoint["filename"]
        url = endpoint["url"]
        use_auth = endpoint["auth"]
        required = endpoint["required"]

        ok, http_status, raw, parsed, error = fetch_json(url, api_key, use_auth)

        entry: dict[str, Any] = {
            "ok": ok,
            "bytes": len(raw) if ok else 0,
            "http_status": http_status,
            "required": required,
        }

        if ok:
            target_path = DATA_DIR / filename
            target_path.write_bytes(raw)
            parsed_cache[filename] = parsed
            print(f"[OK] {filename} ({len(raw)} bytes, HTTP {http_status})")
        else:
            if error:
                entry["error"] = sanitize_text(error, api_key)
            print(
                f"[{'FAIL' if required else 'SKIP'}] {filename} "
                f"(HTTP {http_status}): {entry.get('error', 'unknown error')}",
                file=sys.stderr,
            )
            if required:
                required_failures.append(filename)

        results[filename] = entry

    # Sync task category weekly breakdown (Priority 1: classifications/task, Fallback: rankings-daily categories)
    tc_ok, tc_entry = sync_task_categories_weekly(
        api_key=api_key,
        rankings_weekly_parsed=parsed_cache.get("rankings_weekly.json"),
        rankings_programming_parsed=parsed_cache.get("rankings_programming.json"),
        synced_at_utc=synced_at_utc,
    )
    results["task_categories_weekly.json"] = tc_entry
    if not tc_ok:
        required_failures.append("task_categories_weekly.json")

    archived_files: list[str] = []
    if is_monday_utc:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        for filename in WEEKLY_ARCHIVE_FILES:
            if results.get(filename, {}).get("ok"):
                src = DATA_DIR / filename
                dst = HISTORY_DIR / f"{today_utc}_{filename}"
                shutil.copy2(src, dst)
                archived_files.append(dst.name)
                print(f"[ARCHIVE] {dst.relative_to(REPO_ROOT)}")

    status_payload: dict[str, Any] = {
        "synced_at_utc": synced_at_utc,
        "weekly_archive_created": bool(archived_files),
        "archived_files": archived_files,
        "files": results,
    }

    status_text = sanitize_text(
        json.dumps(status_payload, ensure_ascii=False, indent=2) + "\n",
        api_key,
    )
    (DATA_DIR / "sync_status.json").write_text(status_text, encoding="utf-8")
    print(f"[STATUS] Wrote data/sync_status.json at {synced_at_utc}")

    if required_failures:
        print(
            f"Required endpoints failed: {', '.join(required_failures)}",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
