# Phase 2C — Transaction Safety Hardening Report

## Transaction problems discovered (Step 1 audit)

| Operation | Writes | Commits before | Partial-write risk |
|---|---|---|---|
| `copy_exam` (`/copy_exam/<id>`) | INSERT exam → loop INSERT questions | **commit after exam, commit after questions** | Exam row persisted even if question copy failed → empty/partial copied exam |
| `copy_exam_to_classroom` (`/classrooms/<cid>/copy_exam`) | INSERT exam → loop INSERT questions | same split-commit pattern | same |
| `publish_results` (`/publish_results/<id>`) | UPDATE submissions → UPDATE exams.published | single commit at end | **already atomic** — verified, no change needed |
| `publish_result` (`/publish_result/<id>`) | single UPDATE exams.published | single commit | atomic — no change needed |
| `delete_user` | ~15 sequential DELETEs across 7+ tables | single commit at end | atomic on Postgres (uncommitted work rolls back); noted for later hardening |
| `attempt_exam` POST | INSERT submission → commit → loop INSERT answers → commit → DELETE attempt → commit | **3 commits** | submission can persist without answers if answer loop fails — deferred to later sub-phase per instructions |
| Classroom membership / archive-restore | single/few UPDATEs+INSERTs | single commits | low risk |

All writes in each operation share one checked-out `DatabaseConnection` (one pooled conn) — verified; no cross-connection transaction splitting.

## Files changed

- `app.py` — `copy_exam` and `copy_exam_to_classroom` wrapped in try/except with single end-of-block `conn.commit()` and `conn.rollback()` on any exception.
- `tests/test_transactions.py` — new isolated suite (7 tests).

No schema, data, UI, route, permission, redirect, flash, or workflow changes. Pooling (2B) and all Phase 1 security fixes preserved — `rollback()` on the facade + `release()` rollback-on-return are compatible (double-rollback is a no-op).

## Transaction boundaries — before vs after

**Before** (`copy_exam`):
```
INSERT exam → COMMIT → last_insert_id → loop INSERT questions → COMMIT
```
Failure during question loop ⇒ orphan exam row committed.

**After**:
```
try:
  INSERT exam → last_insert_id → loop INSERT questions → COMMIT
except: ROLLBACK → close → flash danger → redirect
```
Any failure ⇒ entire copy rolled back; no duplicate/partial exam. Question order, marks, settings, classroom, ownership preserved (same INSERT statements, same order).

`copy_exam_to_classroom` identical treatment (exam + questions in one txn; failure → rollback + redirect to `/classrooms/<cid>`).

## Tests — exact results

`pytest tests/test_transactions.py` → **7/7 passed**:
- Structure: `copy_exam` try-block has exactly 1 commit after both INSERTs; rollback present; `copy_exam_to_classroom` same; `publish_results` both UPDATEs precede single commit; `publish_result` single commit.
- Behavioral (FakeConn): success → 1 commit/0 rollback; mid-loop failure → 0 commits/1 rollback; partial insert → no commit.

Regression: `test_db_pool.py` 10/10, `test_security_unit.py` + `test_auth_security.py` 29/29 — **all green** (46 total + 7 new).

## Intentionally left unchanged (risks for later sub-phase)

- **`attempt_exam` submission** — 3-commit sequence (submission → answers → attempt cleanup). A failure after the first commit can leave a submission without answers. Recommend Phase 2C-2: single transaction.
- **`delete_user`** — ~15 DELETEs in one transaction already (single final commit) but no try/except → an exception mid-cascade relies on pooled `release()` rollback; works, but an explicit try/rollback + error flash would be cleaner.
- **`select_questions`/`add_questions` loops** — commit-per-batch patterns; partial question sets possible on mid-loop failure (lower severity — draft exams only).

## Remaining risks

- `last_insert_id()` uses `lastval()` — correct only within the same uncommitted transaction on the same pooled conn; preserved by keeping it inside the try block before commit ✅.
- Pool `release()` already rolls back — defense in depth confirmed.
- Live end-to-end copy/publish not exercised (would write real rows); structure + simulation tests cover the logic.
