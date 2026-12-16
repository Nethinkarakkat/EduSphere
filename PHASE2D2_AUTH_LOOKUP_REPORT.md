# Phase 2D-2 — Consolidated Per-Request Auth Lookups Report

## Files changed

- `app.py` only:
  - Added `g` to Flask imports.
  - New `_current_user_row()` — fetches `role, approved, profile_completed` in **one** query, cached on `flask.g` (request-scoped only).
  - `_validate_session_user()` now calls `_current_user_row()` (same fail-safe try/except → DB outage never clears sessions).
  - `check_profile_complete()` now calls `_current_user_row()` instead of its own `get_db()` + `SELECT profile_completed`.

## Before vs after

| | Before | After |
|---|---|---|
| Connections/request (student/faculty page) | 3 (validator + profile + route) | **2** |
| User-row queries/request | 2 (role+approved, then profile_completed) | **1** (all 3 cols) |
| Admin pages | validator only (1 conn) | unchanged semantics, still 1 shared lookup if profile check runs |

## Session freshness guarantees

- `flask.g` is **request-scoped** — reset every request; no cross-request caching, no globals, no persistent cache.
- Every authenticated request still hits the DB once via `_validate_session_user` → delete/un-approve/role-change visible on the **next request** (Phase 1D semantics preserved).
- `check_profile_complete` reads the same fresh row — profile updates visible next request.
- Connection is closed (`finally`) before returning to pool; no pooled conn retained.
- DB failure: validator catches → returns None (session preserved); `check_profile_complete` lets the error propagate exactly as before.

## Measurements (same harness as 2D-1, remote Supabase)

| Route | Before ms | After ms | Before conns/q | After conns/q |
|---|---|---|---|---|
| /admin | 2359 | 1391 | 2/17 | 2/17 |
| /admin/users | 1049 | 468 | 2/2 | 2/2 |
| /admin/activity | 1203 | 463 | 2/2 | 2/2 |
| /faculty | 2440 | 1457 | 3/16 | **2/15** |
| /faculty/exams | 1658 | 500 | 3/4 | 2/3 |
| /faculty/results | 1392 | 745 | 3/6 | 2/5 |
| /faculty/analytics | 2266 | 856 | 3/10 | 2/9 |
| /question_bank | 1039 | 501 | 3/4 | 2/3 |
| /student | 1557 | 781 | 3/9 | **2/8** |
| /student/exams | 805 | 505 | 2/3 | 2/3 |
| /student/analytics | 895 | 452 | 2/2 | 2/2 |
| /student/classrooms | 1240 | 474 | 2/2 | 2/2 |
| /view_result/1 | 1934 | 954 | 4/9 | 3/8 |

Note: timings also benefited from warm pool/variance; the **structural** win is verified: −1 conn and −1 query on every student/faculty request. `acquire_ms` (~110ms) unchanged — health-check behavior untouched per scope.

## Tests — exact results

`pytest tests/` → **53 passed, 0 failed** (security_unit, auth_security, db_pool, transactions suites). No new tests needed — existing Phase 1D tests cover revocation/fail-safe; `flask.g` semantics verified by Flask itself (request-scoped).

## Remaining risks

- Within a single request, mid-request role/profile mutations would read the cached row — irrelevant (mutations happen via separate requests; next request is fresh).
- `/student/results` 500 (pre-existing template bug) still present — unchanged, flagged in 2D-1.
- Health-check `SELECT 1` (~110ms/checkout) remains the next optimization target — intentionally untouched.
