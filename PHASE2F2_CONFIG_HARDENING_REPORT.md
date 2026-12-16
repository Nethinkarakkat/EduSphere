# Phase 2F-2 — Production Configuration Hardening Report

## Files changed

- `app.py` — new `_default_admin_password()` helper; all 3 bootstrap call sites now use it.
- `tests/test_auth_security.py` — +5 `AdminBootstrapPasswordTests`.

## Bootstrap behavior (verified by inspection)

| Site | When it runs | Overwrite risk |
|---|---|---|
| `init_postgres_db` (~L925) | Only when `users` table doesn't exist (fresh DB) | None — table absent |
| `init_db` SQLite branch (~L1115) | Only on fresh SQLite DB creation | None |
| `migrate_db` SQLite path (~L1243) | Every startup **but** guarded by `SELECT id FROM users WHERE role='admin'` + `INSERT OR IGNORE` | **None** — existing admin always wins |

Existing administrator accounts/passwords are never touched — bootstrap only creates the *first* admin on an empty/fresh database.

## Previous vs new behavior

**Before**: all 3 sites used `os.environ.get("DEFAULT_ADMIN_PASSWORD", "admin")` — silent `"admin"` fallback everywhere, including production fresh-DB bootstrap.

**After** — `_default_admin_password()`:
- `DEFAULT_ADMIN_PASSWORD` set → used (unchanged).
- Missing + `IS_PRODUCTION` → `RuntimeError` with clear non-sensitive message (no value echoed); startup fails safely inside the existing try/except → raise path.
- Missing + dev → `"admin"` fallback preserved for local convenience.

`SECRET_KEY` production requirement verified unchanged (Phase 1A — env-required, no logging).

## Environment variable requirements

**Mandatory (production)**: `SECRET_KEY`, `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_KEY`/`SUPABASE_SERVICE_KEY`, `DEFAULT_ADMIN_EMAIL`, `DEFAULT_ADMIN_PASSWORD` (only needed on fresh-DB bootstrap — set it anyway).
**Optional**: `DB_POOL_MIN` (1), `DB_POOL_MAX` (5), `DB_POOL_TIMEOUT` (10), `DB_POOL_HEALTHCHECK_MAX_IDLE` (30), `RATELIMIT_STORAGE_URI` (Redis — required only if Gunicorn workers > 1), `FLASK_DEBUG`, `DEFAULT_ADMIN_EMAIL` (has dev default).

## Tests — exact results

`AdminBootstrapPasswordTests` (5): production-missing→RuntimeError ✅, production-set→used ✅, dev-fallback→"admin" ✅, dev-env→used ✅, source has no `"admin"` literal fallback + exactly 3 call sites ✅.

Full suite: **63/63 passed** (was 58 + 5 new). No production data touched; tests are source-exec + env mocks only.

## Confirmation

Existing admins untouched (bootstrap guards verified). Login behavior unchanged. All Phase 1/2B–2E fixes preserved — 3-line-equivalent change. Not deployed.
