# Phase 2C-3 — User Deletion Transaction Safety Report

## Audit findings (Task 1)

`delete_user` (`/delete_user/<id>`, admin-only via `require_role("admin")` + Phase 1B POST + CSRF):

**Tables affected** (all on one checked-out pooled connection):
- Always: `submission_answers` (via submissions→student), `submissions`, `exam_attempts`, `classroom_members`, `activity_log`, `users`.
- Faculty only (`user["role"]=="faculty"`): additionally `submission_answers`/`submissions`/`exam_attempts`/`questions`/`classroom_members` scoped to the faculty's exams & classrooms, then `classrooms`, `exams`, `question_bank`.

**Commits before**: single `conn.commit()` after all DELETEs — already atomic on Postgres (uncommitted work rolls back on error/close). **However**: no try/except — an exception mid-cascade produced a 500 and left the pooled connection checked out until GC.

**FK constraints**: none declared in schema (manual cascade order used — preserved verbatim). Redundant duplicate `DELETE FROM exam_attempts ... faculty_id` kept as-is (idempotent, order preserved per rules).

**External operations**: **profile pictures in Supabase Storage are NOT deleted** — orphaned files remain after user deletion. Documented risk; not fixed (no cleanup system per scope).

**Pre-existing quirk**: no `if not user` guard — deleting a non-existent ID raises TypeError → 500 (unchanged; noted).

## Change applied (Task 2)

Wrapped the entire cascade in `try/except`: on any exception → `conn.rollback()` → `conn.close()` → flash "Failed to delete user. Please try again." → redirect `/admin/users`. Success path identical: `conn.commit()` → close → `log_activity` → flash "User deleted." → redirect.

- All DELETEs remain in one transaction on one pooled connection.
- Pool compatibility: `release()` rollback-on-return is defense-in-depth; `self.conn=None` after close prevents reuse.
- Authorization, confirmation modal flow (Phase 1B POST form), redirects, flash messages preserved.

## Files changed

- `app.py` — `delete_user` body only.
- `tests/test_transactions.py` — +3 deletion-structure tests.

## Tests — exact results

`pytest tests/` → **53 passed, 0 failed**:

- `UserDeletionTransactionTests` (3): single commit inside try; all 6+ table DELETEs inside txn incl. faculty cascade; `DELETE FROM users` last; `require_role("admin")` preserved.
- Prior suites green: transactions 11, pool 10, security+auth 29, plus earlier = 53 total.

No real users deleted; structure + mock-level verification only.

## Remaining limitations

- **Supabase Storage orphans**: deleted users' `profile-images` objects persist — needs a separate storage-cleanup decision (out of scope).
- **Missing-user 500**: `user["role"]` on nonexistent ID — pre-existing, unchanged.
- Live delete not exercised (would remove real records); manual test on a disposable account recommended before deploy.
- `select_questions`/`add_questions` question-loop commits remain as documented — untouched per instructions.
