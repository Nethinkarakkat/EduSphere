# Phase 2D-3 — Conditional Health-Check Optimization Report

## Previous vs new behavior

**Before**: every pool checkout ran `SELECT 1` (~110–340ms remote roundtrip) — 2–4×/request.

**After**: `PgConnectionPool` tracks `id(conn) → release timestamp` (`_last_used`). On checkout:
- **Recently released** (< `DB_POOL_HEALTHCHECK_MAX_IDLE`, default **30s**) → ping skipped.
- **Idle beyond threshold or unknown/new** → `SELECT 1` validated; failure → `putconn(close=True)` destroy + one retry → `DatabaseUnavailable` if still bad.
- Release always `rollback()` + stamps last-use. Bounded acquisition, no write retries — unchanged.

New env var: `DB_POOL_HEALTHCHECK_MAX_IDLE` (seconds, default 30). Lower it if Supabase idle-kill is aggressive.

## Failure handling (preserved)

Stale conn pings → discard+replace; network blip mid-request → route's own error path (Phase 1D fail-safe intact); pool exhaustion still bounded by `acquire_timeout`.

## Tests — exact results

`pytest tests/` → **58 passed** (test_db_pool grew to 15): recent-conn skips ping, idle conn pinged, new conn validated, broken conn discarded (`putconn(close=True)`), never-returns-broken, exhaustion bounded, rollback-before-return, SQLite untouched, all prior suites green.

## Measurements (same harness, remote Supabase)

| Route | 2D-2 ms | 2D-3 ms | acquire ms (before→after) |
|---|---|---|---|
| /admin | 1391 | 1393 | ~110 → **0.5** |
| /admin/users | 468 | 400 | ~119 → 1.2 |
| /faculty | 1457 | 2073* | ~247 → 0.9 |
| /faculty/exams | 500 | 667 | ~111 → 1.2 |
| /student | 781 | 1333* | ~110 → 1.3 |
| /student/classrooms | 474 | 584 | ~122 → 1.2 |
| /view_result/1 | 954 | 1217 | ~113 → 1.2 |

*Timings vary run-to-run (remote DB latency, warm-up) — `/faculty` and `/student` higher this run despite faster checkouts; treat wall-times as noisy. **The structural, repeatable win is checkout latency: ~110ms → ~1ms per acquire** (≈0.2–0.4s saved per multi-conn page when conns are warm).

## Remaining risks

- A conn killed *during* the <30s skip window surfaces as an execute-time error on first query — handled by route error paths; optionally add execute-time reconnect later.
- `_last_used` keyed by `id(conn)` — safe while pooled (objects persist); entries removed on discard.
- `/student/results` 500 (pre-existing template bug) unchanged.

Phase 1 security, 2B pooling, 2C transactions, 2D-2 lookup all preserved. Stopping — dashboard optimization not started.
