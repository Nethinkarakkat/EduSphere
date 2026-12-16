# Phase 2E-2 — `/student/results` HTTP 500 Fix Report

## Root cause

`student_results()` (`app.py:5860`) renders a **results-list** context (`results`, `student`, `pass_count_val`, `fail_count_val`) — but commit `45b143c` ("Mobile Layout") had overwritten `templates/student/student_results.html` with the **single-exam result-card** template (identical to `results.html`, which `view_result` uses correctly). The card template references `exam.title`, `score`, `total`, `faculty`, `classroom` — none provided → `UndefinedError` → 500.

The route was never wrong; the template was clobbered. Git history confirmed: `6b37d38`/`48d2ebc`/`b0d707f` versions were the proper "Result History" list page using exactly the route's context vars.

## Fix applied

Restored `templates/student/student_results.html` from `b0d707f` (last known-good list version, 140 lines) — the version the route was designed for. **No `app.py` changes.** No arbitrary `exam` object passed (that would have been wrong — the page lists multiple exams).

## Files changed

- `templates/student/student_results.html` — restored list template (includes CSV/PDF export buttons linking to existing `/student/results/export*` routes).

## Verification

- `GET /student/results` (enrolled student, forged session) → **200**, contains "Result History".
- Ownership filtering unchanged: route still `WHERE submissions.student_id=%s`; role guard `session.role=="student"` + `check_profile_complete` intact.
- Export routes untouched; they render independently of this template.
- `pytest tests/` → **58/58 passed**.

## Preserved

All Phase 1 security, 2B pool, 2C transactions, 2D optimizations — zero `app.py` changes this phase. AuthZ, result calculations (`is_pass`, pass/fail counts), ordering (`submitted_at DESC`) all unchanged.

## Notes

- Student with zero results renders the template's `{% else %}` empty state (verified in template source).
- `results.html` (single-exam card for `/view_result`) is a separate, working template — untouched.
