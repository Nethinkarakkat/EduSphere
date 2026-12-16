# Login CSRF 400 — Investigation & Fix Report

## Root cause

**Not a code defect in the form or CSRF config** — verified end-to-end locally:

- `templates/auth/login.html` renders `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">` inside `<form method="POST" action="/login">` (line ~123) plus the `<meta name="csrf-token">` for the fetch interceptor. Standalone template (no base.html inheritance) — correct.
- No JavaScript intercepts the form — plain HTML POST.
- `CSRFProtect(app)` unconditional at `app.py:88`; `flask-wtf==1.2.2` pinned.
- Local reproduction: `GET /` → 200 with token field; `POST /login` no token → **400**; with token → **200** (passes CSRF, reaches auth).

**Actual cause**: the production 400 came from a **stale cached login page**. Commit `be54419` (pre-`12ac951`) shipped an older `login.html` without the CSRF field while the backend had no CSRF either — login worked. After `12ac951` deployed, browsers holding the cached token-less form submitted without `csrf_token` → "The CSRF token is missing." The error is consistent with CSRFProtect being active (only exists in 12ac951+).

## Fix applied (`app.py` only)

New `@app.after_request _no_store_auth_pages`: sets `Cache-Control: no-store` on GET responses for `/`, `/login`, `/signup`, `/complete_profile` — auth pages embed per-session CSRF tokens, so they must never be browser-cached. Prevents recurrence after any future deploy.

## Files changed

- `app.py` — +9 lines (after_request hook).
- `tests/test_security_unit.py` — +2 regression tests (12/12 pass).

## Verification

- `GET /` → `Cache-Control: no-store`, token field present.
- `POST /login` without token → 400; with token → 200 (auth flow reached).
- CSRF remains fully enabled — no exemptions, no disabled flags, tokens unchanged.

## Remaining production steps

1. Commit + push this fix.
2. After deploy, **hard-refresh** (`Ctrl+F5`) the login page once to clear any cached copy — subsequent loads are `no-store`.
3. Confirm `POST /login` returns 302/200, not 400.
