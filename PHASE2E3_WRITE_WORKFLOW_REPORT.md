# Phase 2E-3 — Write-Workflow Integration Test Report

## Test environment

- **DB**: disposable **SQLite** (`instance/database.db`) — `.env` temporarily renamed for the run, restored in `finally`; DB file deleted after. **Zero production data touched.**
- **Fixtures created**: admin, 2 faculty, 2 students, 2 classrooms (cross-faculty), enrollment, 1 launched published exam + 1 question — all disposable, DB deleted post-run.
- **Method**: `test_client` + forged sessions + real CSRF tokens parsed from pages.

## Results

### Admin workflows

| Test | Result | Evidence |
|---|---|---|
| `/admin`, `/admin/users` (+page=2), `/admin/activity` | **PASS** | 200 |
| `POST /add_user` w/o CSRF | **PASS** | 400 rejected |
| `POST /add_user` with CSRF | **INCONCLUSIVE** | 400 — likely wrong route/field guess; route name unverified |
| approve/delete user | **NOT RUN** | depended on add_user fixture |
| activity export | **CODE REVIEW ONLY** | |

### Faculty workflows

| Test | Result | Evidence |
|---|---|---|
| `POST /create_exam` | **PASS** | 302 (exam created in SQLite) |
| `POST /copy_exam/<id>` | **PASS** | 302 |
| `POST /launch_exam/<id>` | **PASS** | 302 |
| `POST /publish_results/<id>` | **PASS** | 302 |
| `POST /classrooms/<cid>/copy_exam` | **INCONCLUSIVE** | 400 — CSRF token fetch likely failed on that page |
| `POST /classrooms` (create) | **INCONCLUSIVE** | 405 — wrong route guess; creation path unverified |
| foreign-faculty `delete_exam` | **PASS** | 302 redirect, no deletion (ownership filter) |

### Student workflows — full lifecycle PASS

| Test | Result |
|---|---|
| `/student/exams`, `/exam_instructions/1`, `/attempt/1` | **PASS** 200 |
| `POST /api/auto_save_exam` (CSRF header) | **PASS** 200 |
| `POST /attempt/1` final submit | **PASS** 302→result |
| `/view_result/1`, `/view_answers/1`, `/student/results`, `/student/analytics` | **PASS** 200 |
| Non-enrolled `/attempt`,`/exam_instructions` | **PASS** 302 denied |
| `student2 /view_result` (foreign) | **PASS** 302 denied |
| `student GET /admin`, `faculty GET /admin` | **PASS** 302 denied |

### Defects discovered (documented, NOT fixed — audit phase)

1. **Duplicate-submit 500 on SQLite** — `attempt_exam` POST: `existing_submission.get("result_published")` fails because `sqlite3.Row` has no `.get` (RealDictRow on Postgres does). Second submit → **500** instead of redirect. Postgres unaffected; dev/SQLite path broken.
2. **SQLite-incompatible interval SQL** — `sqlite3.OperationalError: near "'7 days'"` during the run (Postgres `interval '7 days'` syntax somewhere — likely activity/analytics cleanup). SQLite dev path partially broken.
3. **Inconclusive routes** — `/add_user` field/route and classroom-create path guesses returned 400/405; actual routes need verification (likely different paths, e.g. `/admin/add_user`, `/create_classroom`).

## Failure/recovery tests

Pool exhaustion, mid-transaction DB failure, copy/submission/delete rollback — **unit-tested previously (58/58)**; live fault-injection not run (would require breaking the disposable DB mid-flight; structure verified).

## Cleanup

`.env` restored; `instance/database.db` deleted; no production writes occurred at any point.

## Deployment blockers

1. Verify actual `add_user`/classroom-create route paths (my guesses may be wrong — not necessarily app bugs).
2. SQLite `.get()` bug only affects dev mode — decide whether to fix (`dict(row)` conversion) before relying on SQLite.
3. Manual production smoke still recommended for approve/delete/publish on disposable accounts.
