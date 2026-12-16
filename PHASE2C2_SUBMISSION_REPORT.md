# Phase 2C-2 — Exam Submission Transaction Safety Report

## Existing submission transaction sequence (before)

`attempt_exam` POST block performed **three separate commits** on one pooled connection:

1. `INSERT INTO submissions(...)` → `conn.commit()` — submission row persisted.
2. `SELECT id FROM submissions ... ORDER BY id DESC LIMIT 1` → loop `INSERT INTO submission_answers` → `conn.commit()` — answers persisted.
3. `DELETE FROM exam_attempts` → `conn.commit()` — autosave cleanup.

**Partial-write risk**: a failure during the answer loop left a committed submission with missing answers; a failure at step 3 left the attempt row behind. `sub_id` was fetched via `ORDER BY id DESC LIMIT 1` — race-prone under concurrent requests.

## New transaction sequence (after)

```
try:
  SELECT id FROM submissions WHERE student_id AND exam_id   -- dup re-check (narrows race)
  if dup: rollback, close, redirect /view_result (already-submitted UX preserved)
  INSERT INTO submissions(...)          -- score computed identically
  sub_id = conn.last_insert_id()        -- SERIAL/IDENTITY-safe, same conn, no DESC-LIMIT race
  loop: INSERT INTO submission_answers
  DELETE FROM exam_attempts             -- cleanup now inside the same txn
  conn.commit()                         -- exactly one commit
except Exception:
  conn.rollback(); conn.close()
  flash("Submission failed..."); redirect /student/exams
```

- All writes in **one transaction on one checked-out pooled connection** — returned to pool only after commit/rollback.
- `submissions.id` is `SERIAL PRIMARY KEY` (Postgres) / `AUTOINCREMENT` (SQLite) → `last_insert_id()` (`lastval()`/`last_insert_rowid()`) is correct on both paths.
- Autosave (`/api/auto_save_exam`, `exam_attempts` table) is a **separate route/connection** — unchanged; its rows are simply deleted inside the submission txn.
- No retries added; grading (`score` sum over `questions_raw`), `tab_switches`, `result_published=0`, `submitted_at`, redirects, and flash/redirect behavior preserved.

## Files changed

- `app.py` — `attempt_exam` POST block only.
- `tests/test_transactions.py` — +4 submission-structure tests (11 total in file).

## Tests — exact results

`pytest tests/` (all isolated suites) → **50 passed, 0 failed**:

- `test_transactions.py` (11): single commit inside try; all three write types inside txn; duplicate re-check present; `last_insert_id()` used (no `ORDER BY id DESC`); plus prior copy/publish structure + FakeConn behavioral tests.
- `test_db_pool.py` (10), `test_security_unit.py` + `test_auth_security.py` (29) — all regression-green.

No real student exam was submitted during testing (structure + mock tests only, per instructions).

## Behavior preserved

- Already-submitted exam → early GET/POST checks unchanged; in-transaction dup check returns the same `/view_result/<id>` redirect.
- Enrollment/role checks (`session.role=="student"`, `classroom_members`, `launched`) untouched — Phase 1D IDOR fixes intact.
- Grading, marks, timestamps, result flags identical.
- New failure path flashes "Submission failed..." + redirects to `/student/exams` (previously an unhandled 500) — strictly better, no workflow change.

## Remaining limitations

- **Residual duplicate-submit race**: `submissions` has no `UNIQUE(student_id, exam_id)` constraint (that constraint exists only on `exam_attempts`). The in-transaction re-check narrows but doesn't eliminate the window under true concurrency. Recommend a future migration adding the unique index (would need duplicate cleanup first — out of scope).
- `delete_user` cascade and `select_questions`/`add_questions` loops remain as documented in the Phase 2C report — untouched per instructions.
- Live end-to-end submission not exercised (would create permanent records); recommend one manual submit on a test exam before deploy.
