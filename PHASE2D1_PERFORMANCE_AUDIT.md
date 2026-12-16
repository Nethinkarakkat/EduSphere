# Phase 2D-1 — Backend Performance Audit

Audit-only. No source files modified.

## Methodology

- Harness: `app.test_client()` with session-forged real users (admin id, first faculty, an enrolled student). `DatabaseConnection.__init__`/`execute` monkeypatched to count connections & queries; `PgConnectionPool.acquire` timed for checkout+health-check cost.
- Each route warmed once, then measured once (remote Supabase Postgres, ~150–350ms/query roundtrip dominates).
- Measured = live timings; inspection = code reading. Labeled accordingly.

## Baseline vs earlier

Earlier `/student` ≈ **2.6s** (pre-pool, connection-per-query). Now **0.8–2.4s** across routes — pooling is working (connections are reused checkouts, not fresh TCP+TLS).

## Route measurements (measured)

| Route | ms | conns | queries | avg acquire ms | notes |
|---|---|---|---|---|---|
| /admin | 2359 | 2 | 17 | 277 | heaviest query count |
| /admin/users | 1049 | 2 | 2 | 239 | |
| /admin/activity | 1203 | 2 | 2 | 246 | unpaginated list |
| /faculty | 2440 | 3 | 16 | 189 | heaviest overall |
| /faculty/exams | 1658 | 3 | 4 | 341 | |
| /faculty/results | 1392 | 3 | 6 | 188 | |
| /faculty/analytics | 2266 | 3 | 10 | 266 | |
| /question_bank | 1039 | 3 | 4 | 162 | |
| /student | 1557 | 3 | 9 | 172 | was 2600 pre-pool |
| /student/exams | 805 | 2 | 3 | 205 | |
| /student/results | 837 | 2 | 3 | 208 | **500 — template bug** (below) |
| /student/analytics | 895 | 2 | 2 | 193 | |
| /student/classrooms | 1240 | 2 | 2 | 296 | |
| /attempt/1 | 719 | 2 | 2 | 162 | 302 (already submitted) |
| /view_result/1 | 1934 | 4 | 9 | 170 | result card render |

## Findings

### 1. Pool health-check overhead is now the biggest per-request cost (measured)

`SELECT 1` on every checkout ≈ **160–340ms** (one remote roundtrip). Pages acquire 2–4 conns → **0.4–1.0s of pure health-check latency per request**. The pool eliminated connect cost but the liveness ping now dominates checkout. Options (Phase 2D-2): ping only on *reuse-after-idle* (track last-used timestamp, skip ping if <N sec), or rely on `conn.closed`+rollback and handle `OperationalError` at execute-time with one reconnect. Do **not** remove checks blindly — Supabase kills idle conns.

### 2. Auth/profile lookups — 2 connections + 2 queries per request, duplicated data (inspection)

- `_validate_session_user()` → conn + `SELECT role, approved`.
- `check_profile_complete()` → conn + `SELECT profile_completed` — **same `users` row, different columns**.
- Both run for every authenticated request (admin skips profile check but still pays validator).
- **Recommendation (low risk)**: merge into one `before_request` lookup fetching `role, approved, profile_completed` once, stash on `flask.g`, have both checks read it. Removes 1 conn + 1 query per request. Must preserve fail-safe semantics (Phase 1D) — cache only within the request, never across requests (no stale-auth risk).
- `log_activity()` → +1 conn per logged action (login, submissions, exports). Could share the request's connection or batch — lower priority.

### 3. Dashboard query counts (measured)

- `/admin` 17 queries, `/faculty` 16, `/faculty/analytics` 10 — aggregate stats + per-section queries; no obvious N+1 loops found in inspection, but multiple round trips could be consolidated into fewer queries (e.g., combined COUNT aggregates). Est. saving 100–300ms/page.
- `check_profile_complete`+validator add ~2 round trips to every page (see #2).

### 4. Bug found (unrelated to perf, pre-existing)

`GET /student/results` → **500**: `student_results.html` line 4 references `{{ exam.title }}` in `page_sub` block but `student_results()` doesn't pass `exam`. Template/route mismatch — needs a separate fix decision (not a Phase 2D perf item; flagged for report).

### 5. Pagination opportunities (inspection)

Unpaginated full-table fetches: `/admin/activity` (activity_log grows forever), `/admin/users`, `/admin/activity/export*` (exports legitimately need all rows), `/faculty/results`, question lists. Recommend LIMIT/OFFSET or keyset pagination for activity_log + users in a later phase; exports must keep full data.

### 6. Pool evaluation (measured)

- Checkout+ping ≈160–340ms; release is local (rollback) ≈free.
- Reuse confirmed: conns per request ≈ auth(2–3) not per-query; pool prevents ~10+ fresh connects/page.
- No exhaustion observed (max 4 conns/request, pool max 5/worker — headroom thin under concurrent load; consider `DB_POOL_MAX` review if workers>1).
- `acquire_timeout=10s` never hit.

## Prioritized recommendations

| # | Change | Est. saving | Risk |
|---|---|---|---|
| 1 | Conditional health-check (skip ping if conn used <30s ago) | ~0.4–1.0s/page | Low-med — must handle Supabase idle-kill; keep `conn.closed` check + execute-time reconnect fallback |
| 2 | Merge session-validator + profile-complete into one per-request users lookup on `flask.g` | ~0.2–0.4s/page | Low — preserve fail-safe + per-request freshness |
| 3 | Consolidate dashboard aggregate queries | ~0.1–0.3s/page | Low-med — verify identical results |
| 4 | Pagination: activity_log, users list | unbounded growth protection | Low — additive LIMIT/OFFSET, keep exports full |
| 5 | `log_activity` conn reuse | ~0.2s/logged action | Low |
| 6 | Fix `/student/results` 500 (exam undefined) | correctness | trivial template/route fix — separate task |

## Suggested order

2D-2: #2 (auth lookup merge — biggest safe win, touches security path so test heavily) → #1 (health-check tuning with evidence) → #3 → #4 → #5. Item #6 is a bug fix, not perf — recommend handling separately.

## Measured vs estimated

- **Measured**: all timings, conn/query counts, acquire latency, pool reuse, `/student/results` 500.
- **Estimated**: per-change savings (proportional to roundtrip counts), N+1 absence (inspection only — no query-plan profiling done), pagination benefit.
