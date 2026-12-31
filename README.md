# openrouter-stats

Automated daily archive of public OpenRouter model catalog and usage ranking statistics.

Data sourced from OpenRouter (https://openrouter.ai/rankings), licensed under CC BY 4.0.

## Generated Files

All collected snapshots are stored under `data/`:

### Latest Snapshots (overwritten daily)
- `data/models.json` — Full OpenRouter model catalog (`/api/v1/models`). Only the latest snapshot is kept to avoid repository bloat.
- `data/rankings_daily.json` — Daily model usage rankings (`/api/v1/datasets/rankings-daily`).
- `data/rankings_weekly.json` — Weekly model usage rankings (`/api/v1/datasets/rankings-daily?period=week`).
- `data/app_rankings_popular.json` — Popular application rankings (`/api/v1/datasets/app-rankings?sort=popular`).
- `data/session_cost.json` — Session cost statistics (`/api/v1/datasets/session-cost`).
- `data/task_categories_weekly.json` — Weekly task category market share (`/api/v1/classifications/task?window=7d`, with automatic fallback to aggregated `/api/v1/datasets/rankings-daily?period=week&category=<slug>`).
- `data/rankings_programming.json` *(optional)* — Weekly programming category rankings (`/api/v1/datasets/rankings-daily?period=week&category=programming`).
- `data/app_rankings_trending.json` *(optional)* — Trending application rankings (`/api/v1/datasets/app-rankings?sort=trending`).
- `data/app_rankings_coding.json` *(optional)* — Coding category application rankings (`/api/v1/datasets/app-rankings?category=coding`).
- `data/app_rankings_cli.json` *(optional)* — CLI agent subcategory application rankings (`/api/v1/datasets/app-rankings?subcategory=cli-agent`).
- `data/sync_status.json` — Sync metadata (`synced_at_utc`) and per-file fetch status (`ok`, `bytes`, `http_status`).

### Weekly History Archive
- `data/history/YYYY-MM-DD_rankings_weekly.json`
- `data/history/YYYY-MM-DD_app_rankings_popular.json`
- `data/history/YYYY-MM-DD_session_cost.json`
- `data/history/YYYY-MM-DD_task_categories_weekly.json`

Weekly lightweight snapshots are archived every Monday (UTC).

## Automation

GitHub Actions (`.github/workflows/sync.yml`) runs daily at `22:17 UTC` (`07:17 KST`) and supports manual runs via `workflow_dispatch`.
