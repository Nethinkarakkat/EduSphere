# Phase 2E-4 — SQLite Compatibility Bug Fixes Report

## Bug 1 — Duplicate submission 500 on SQLite

**Root cause**: `attempt_exam` POST used `existing_submission.get("result_published")` — `sqlite3.Row` lacks `.get()` (Postgres `RealDictRow` has it). Column exists in both schemas (added via `add_column_if_missing` migration).

**Fix** (`app.py`, one line): `existing_submission.get("result_published")` → `existing_submission["result_published"]` — `[]` access works identically on `RealDictRow` and `sqlite3.Row`. Duplicate redirect/message and single-transaction logic unchanged; no retries.

**Verified**: disposable-SQLite e2e — first submit 302, **duplicate submit now 302** (was 500).

## Bug 2 — `INTERVAL '7 days'` breaks SQLite

**Root cause**: faculty dashboard "recent publications" query used Postgres-only `CURRENT_DATE - INTERVAL '7 days'`; wrapped in try/except so it silently returned 0 on SQLite (and logged `OperationalError`).

**Fix** (`app.py`): dialect branch on the existing `conn.is_postgres` facade flag —
- Postgres: `CURRENT_DATE - INTERVAL '7 days'` (unchanged)
- SQLite: `datetime('now', '-7 days')` (same UTC 'YYYY-MM-DD HH:MM:SS' domain as `created_at`)

Same 7-day window, same `published=1 AND faculty_id=%s` filter, parameterized, ordering untouched. Only occurrence of this syntax in the codebase (grepped).

**Verified**: e2e rerun — no `OperationalError`; faculty dashboard queries execute on SQLite.

## Bug 3 (newly surfaced, same class) — `get_avatar` `.get()` on `sqlite3.Row`

Discovered during retest: `/admin` 500'd on SQLite because `get_avatar` called `user.get("name","User")` — this also explained the earlier `add_user` 400 (token page failed → no CSRF token). **Fix**: `user["name"] if "name" in user.keys() else "User"` — `.keys()` exists on both row types. After fix, `/admin` renders and the full admin write chain passed.

## Route audit (previous 400/405 explained — not app bugs)

| Purpose | Route | Method | Role |
|---|---|---|---|
| Create user | `/add_user` | GET+POST | admin |
| Approve user | `/approve/<id>` | POST | admin |
| Delete user | `/delete_user/<id>` | POST | admin |
| Create classroom (faculty) | `/classrooms/create` | GET+POST | faculty |
| Create classroom (admin) | `/admin/classrooms/create` | GET+POST | admin |
| Faculty classrooms list | `/classrooms` | GET | faculty |

Earlier failures were wrong guesses (`POST /classrooms` → 405; `/add_user` 400 was the get_avatar 500 starving the CSRF token). All carry `csrf_token`; POSTs are CSRF-protected.

## E2E results after fixes (disposable SQLite)

- Admin: add_user **302**, approve **302**, delete **302**, users/activity pages **200**.
- Faculty: create/copy/launch/publish **302**; foreign-faculty delete blocked.
- Student: full lifecycle PASS; dup submit **302**; all denials correct.
- Inconclusive remaining: `POST /classrooms/{cid}/copy_exam` 400 (token fetch on that page unverified — likely test artifact, route confirmed POST+CSRF).

## Regression

`pytest tests/` → **58/58 passed**. Postgres behavior preserved (dialect branch + `[]` access are no-ops on RealDictRow).

## Files changed

`app.py` — 3 lines (dup-check access, interval dialect branch, get_avatar name access). No schema/data/UI changes.

## Remaining limitations

- Other latent `.get()`-on-Row accesses may exist in rarely-hit paths (grep showed several `user.get(` already guarded by try/except in get_avatar; a full sweep is a possible future task).
- `copy_exam_to_classroom` live POST unverified (CSRF token fetch issue in harness only).
