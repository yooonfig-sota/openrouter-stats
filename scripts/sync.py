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
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
HISTORY_DIR = DATA_DIR / "history"

REQUEST_INTERVAL_SECONDS = 2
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

WEEKLY_ARCHIVE_FILES = (
    "rankings_weekly.json",
    "app_rankings_popular.json",
    "session_cost.json",
)


def sanitize_text(text: str, secret: str) -> str:
    """Remove any secret token or Bearer credential from error/log strings."""
    cleaned = text
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._\-]+", "Bearer [REDACTED]", cleaned)
    cleaned = re.sub(r"sk-or-[A-Za-z0-9._\-]+", "[REDACTED]", cleaned)
    return cleaned


def fetch_json(url: str, api_key: str, use_auth: bool) -> tuple[bool, int | None, bytes, str | None]:
    """Fetch URL and validate that response body is valid JSON."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "openrouter-stats-mirror/1.0",
    }
    if use_auth:
        if not api_key:
            return False, None, b"", "Missing OPENROUTER_API_KEY environment variable"
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            status_code = resp.getcode()
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        err_msg = sanitize_text(f"HTTP {exc.code}: {exc.reason}", api_key)
        return False, exc.code, b"", err_msg
    except urllib.error.URLError as exc:
        err_msg = sanitize_text(f"URL error: {exc.reason}", api_key)
        return False, None, b"", err_msg
    except Exception as exc:  # noqa: BLE001
        err_msg = sanitize_text(f"Unexpected error: {exc}", api_key)
        return False, None, b"", err_msg

    try:
        json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        err_msg = sanitize_text(f"Invalid JSON payload: {exc}", api_key)
        return False, status_code, b"", err_msg

    return True, status_code, raw, None


def main() -> int:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    now_utc = dt.datetime.now(dt.timezone.utc)
    synced_at_utc = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    today_utc = now_utc.strftime("%Y-%m-%d")
    is_monday_utc = now_utc.weekday() == 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict[str, Any]] = {}
    required_failures: list[str] = []

    for idx, endpoint in enumerate(ENDPOINTS):
        if idx > 0:
            time.sleep(REQUEST_INTERVAL_SECONDS)

        filename = endpoint["filename"]
        url = endpoint["url"]
        use_auth = endpoint["auth"]
        required = endpoint["required"]

        ok, http_status, raw, error = fetch_json(url, api_key, use_auth)

        entry: dict[str, Any] = {
            "ok": ok,
            "bytes": len(raw) if ok else 0,
            "http_status": http_status,
            "required": required,
        }

        if ok:
            target_path = DATA_DIR / filename
            target_path.write_bytes(raw)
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
