# TTR improvement — AI-assisted workflow (personal metrics)

Snapshot computed **2026-07-29** from Liron's Zendesk solved/closed tickets.
Use this when drafting Show / performance narratives about AI-assisted support work.

## Source data

- Ticket set: `data/solved.json` (up to 1000 most recently updated solved/closed, `assigned:me`)
- Metrics: Zendesk ticket metric sets via `GET /api/v2/tickets/show_many.json?include=metric_sets`
- Optional local cache from that pull: `data/solved_metrics_cache.json` (gitignored; regenerate if missing)
- Primary TTR field: `full_resolution_time_in_minutes.calendar` → days (`/ (60*24)`)
- Solve timestamp: metric `solved_at` (not ticket `updated_at`)

### Exclusions

Two **backlog-cleanup** days (days with ≥5 solves aged >45d) — aged tickets on those days only:

- 2026-03-26
- 2026-05-14

(14 aged tickets excluded in the May–Jul analysis below.)

## Headline comparison (preferred framing)

**May–Jul 2026 vs Feb–Apr 2026**, excluding backlog-cleanup aged tickets:

| Period | Solves | Median TTR | Mean TTR | Closed ≤7d | First-reply median |
|--------|--------|------------|----------|------------|--------------------|
| Feb–Apr 2026 | 50 | **11.3 days** | 23.0 days | 40% | 12 min |
| May–Jul 2026 | 111 | **4.7 days** | 16.5 days | 57% | 13 min |

- Median TTR: **11.3 → 4.7 days (~58% reduction)**
- Mean TTR: 23.0 → 16.5 days (~28% reduction)
- Throughput: ~3.9 → ~8.5 solves/week

### By month (excl. cleanup aged)

| Month | n | Median TTR | Mean TTR | ≤7d |
|-------|---|------------|----------|-----|
| 2026-05 | 15 | 8.8d | 16.0d | 47% |
| 2026-06 | 51 | 4.5d | 15.0d | 57% |
| 2026-07 | 45 | 4.7d | 18.3d | 60% |

Step-change is clearest in **June–July** (~4.5–4.7d). May already improved vs Feb–Apr baseline.

### Sensitivity checks (same windows)

| Filter | Pre median | Post median | Change |
|--------|------------|-------------|--------|
| All (excl. cleanup aged) | 11.3d | 4.7d | −58% |
| TTR ≤60d only | 8.8d | 4.5d | −48% |
| TTR ≤30d only (fresh work) | 7.4d | 4.0d | −46% |
| Raw (no cleanup exclusion) | 14.0d | 6.0d | −57% |

Longer baseline Dec 2025–Apr 2026 → May–Jul: **13.1 → 4.7 days (~64%)**.

## Caveats (keep honest)

1. April 2026 alone was slow (median ~22.9d before cleanup exclusions); do not claim a smooth Apr→Jul decline.
2. June includes a Baker Hughes UAT defect cluster closed in ~1 day each — real closes, but they pull the median down.
3. Sample sizes are modest (50 vs 111 for the headline windows); month-to-month noise is high.
4. Zendesk Search caps / archive behavior limit how far back a full history goes; this analysis used the local 1000-ticket solved pull + live metrics.

## Draft copy (May–Jul framing)

> Adopting an AI-assisted workflow has driven a clear improvement in time-to-resolution. Excluding one-off backlog cleanups, median TTR on my resolved tickets improved from **11.3 days** (Feb–Apr) to **4.7 days** (May–Jul) — a **~58% reduction** — with mean resolution time also down (23.0 → 16.5 days). June and July landed at ~4.5–4.7-day medians, and the share of tickets closed within 7 days rose from 40% to 57%, alongside higher solve throughput. Tickets are being triaged and closed more efficiently, and the trend is holding.

## How to refresh

```bash
source .venv/bin/activate
python zd_pull_solved.py   # refresh data/solved.json if stale
# then re-fetch metric_sets for those ticket IDs (show_many + include=metric_sets)
# and recompute medians by solved_at month / period as above
```

When refreshing for a new Show cycle, update this file’s date, tables, and draft copy — do not invent numbers without re-querying metrics.
