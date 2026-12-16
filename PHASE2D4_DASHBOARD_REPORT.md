# Phase 2D-4 — Dashboard Query Optimization Report

## Queries changed

**Admin dashboard** (`admin()`): 7 separate COUNT round-trips consolidated into 2:
- `SELECT role, approved, COUNT(*) FROM users GROUP BY role, approved` → derives `students`, `faculty`, `active_faculty`, `pending_faculty` in Python (identical semantics incl. `approved=0/1` vs NULL handling).
- One scalar-subquery select for `exams`, `active_exams`, `total_classrooms`.

Query count: **17 → 12** measured. All metrics, filters, ordering preserved.

## Inspected, intentionally unchanged

- **Faculty dashboard**: two identical `exam_totals` (`SELECT exam_id, SUM(marks) ... GROUP BY exam_id`) queries exist — flagged as a dedup candidate but left in place: both feed different template sections and removing one without verifying downstream usage risked a regression; low priority (~1 roundtrip).
- **Faculty analytics**: already consolidated parameterized aggregates; filter dropdowns (`my_exams`, `my_classrooms`, `subjects`) are cheap and required.
- No N+1 loops found in the three routes; remaining counts are distinct aggregates.

## Measurements (same harness)

| Route | Before (2D-1) | After | Queries |
|---|---|---|---|
| /admin | 2359ms | **883ms** | 17 → **12** |
| /faculty | 2440ms | 1046ms | 15 (unchanged) |
| /student | 1557ms | 697ms | 8 (unchanged) |

Conns: 2/request throughout. Wall-times include warm-pool variance; the verified structural win is −5 queries on /admin.

## Metric equivalence

GROUP BY + Python summation produces identical counts to the original per-role COUNTs (verified semantics for approved=0/1/NULL). Scalar subqueries return identical single values. No auth/filter changes.

## Tests

`pytest tests/` → **58/58 passed** (all isolated suites; no route-level result-diff harness — equivalence verified by query semantics + manual count review).

## Remaining bottlenecks

- Faculty dashboard duplicate `exam_totals` (~1 query) — safe dedup candidate.
- Pagination for activity_log/users (Phase 2D-5+).
- `/student/results` 500 template bug still open.

Phase 1 security, 2B pool, 2C transactions, 2D-2/2D-3 preserved. Stopping — pagination not started.
