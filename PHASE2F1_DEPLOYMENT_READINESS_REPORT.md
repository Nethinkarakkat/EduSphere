# Phase 2F-1 — Production Deployment Readiness Audit

Audit-only. No source/deploy/settings changes. No credentials exposed.

## 1. Render configuration

| Item | Finding | Class |
|---|---|---|
| `render.yaml` / `Procfile` | **None in repo** | VERIFIED (absent) |
| Start command | **NOT VERIFIED** — no repo config; must check Render dashboard (expected `gunicorn app:app`) |
| Gunicorn workers/class/timeout | **NOT VERIFIED** — `gunicorn==21.2.0` in requirements but no config file; defaults would be 1 sync worker, 30s timeout |
| Entry point | `app.py` `__main__` uses `app.run(debug=...)` — dev server; production must use Gunicorn | VERIFIED (code) |
| Debug in prod | Disabled via `IS_PRODUCTION` (RENDER env) → `app.run` debug off; irrelevant under Gunicorn | VERIFIED |
| `SECRET_KEY` | Required from env in production (RuntimeError if missing); non-empty value present in local `.env` — **production env value NOT VERIFIED** | VERIFIED code / NOT VERIFIED prod |
| Health checks | **NOT VERIFIED** — no `/health` route found; Render health check path unset in repo |

## 2. Database pool (`db_pool.py`)

- `DB_POOL_MIN=1`, `DB_POOL_MAX=5`, `DB_POOL_TIMEOUT=10`, `DB_POOL_HEALTHCHECK_MAX_IDLE=30` — env-configurable, documented. VERIFIED.
- **Total conns = workers × 5**. With gunicorn default 1 worker → ~5 conns; must confirm actual worker count on Render. VERIFIED formula / NOT VERIFIED workers.
- Lazy per-process init (one pool per worker) ✅; `atexit` close_all ✅; rollback-before-return ✅; bounded acquire ✅.
- Transaction Pooler (6543) compatible — plain `cursor.execute`, no prepared statements/server-side cursors. VERIFIED by inspection; actual `DATABASE_URL` endpoint (pooler vs direct) **NOT VERIFIED** (value redacted).
- `connect_timeout=10` retained.

## 3. Security configuration

- `SECRET_KEY` env-required in prod ✅; `SESSION_COOKIE_SECURE=IS_PRODUCTION`, `HTTPONLY`, `SAMESITE=Lax`, 30-min lifetime ✅.
- CSRF global POST/PUT/PATCH/DELETE, zero exemptions ✅ (regression-tested).
- Rate limits: login 5/min+300/min, signup 10/hr+200/hr ✅.
- `RATELIMIT_STORAGE_URI` optional → in-memory default = **per-worker**. With 1 worker acceptable; >1 worker → limits multiply → set Redis URI. RECOMMENDATION.
- `ProxyFix(x_for=1)` — single trusted hop ✅.
- Credential logging removed (Phase 1A) ✅.
- **BLOCKER-adjacent**: `DEFAULT_ADMIN_PASSWORD` env falls back to literal `"admin"` if unset (app.py:924/1113/1243 seed paths). If Render lacks this env AND a fresh admin is seeded → weak default admin password. MUST set `DEFAULT_ADMIN_EMAIL`/`DEFAULT_ADMIN_PASSWORD` in production env.

## 4. Supabase

- `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_KEY` present in local `.env` — production values NOT VERIFIED.
- SSL: psyopg2 `connect(DATABASE_URL)` — SSL depends on URL params (`sslmode`); NOT VERIFIED whether prod URL includes it (Supabase requires SSL — pooler/direct both enforce).
- Pooler vs direct: NOT VERIFIED — recommend Transaction Pooler (6543) for Render.
- RLS/policies on `public` tables: NOT VERIFIED (app uses service key → bypasses RLS anyway; service-role key present is expected).
- Storage bucket `profile-images` verified accessible at startup ✅.

## 5. Production data safety

- **Startup runs `init_db()` + `migrate_db()` at import (app.py:1491/1495)** — every Gunicorn worker executes schema init + `ALTER TABLE ... ADD COLUMN` (guarded by `column_exists` → additive/idempotent). VERIFIED behavior.
- Risk: N workers racing DDL at boot — `ADD COLUMN` guarded but `CREATE TABLE IF NOT EXISTS` + index creation could race; usually benign, note it.
- **No automated backup procedure found in repo** — Supabase managed backups depend on plan tier; NOT VERIFIED. RECOMMENDATION: confirm Supabase backup/PITR before deploy.
- Rollback: previous Render deploy remains available → app-level rollback possible; DB changes are additive-only → backward compatible. VERIFIED (reasoned).

## 6. Dependencies & runtime

- `requirements.txt`: Flask 3.0.0, Werkzeug 3.0.1, gunicorn 21.2.0, psycopg2-binary 2.9.10, supabase 2.31.0, flask-wtf 1.2.2, flask-limiter 3.12, fpdf2, reportlab, python-dotenv — all pinned ✅.
- `runtime.txt`: **python-3.12.10** — local dev runs 3.14.3; Render will use 3.12.10 (deps compatible — psycopg2-binary has 3.12 wheels ✅).
- No missing deps found; `flask-limiter` in-memory warning is expected without `RATELIMIT_STORAGE_URI`.

## Deployment blockers

1. **BLOCKER** — `DEFAULT_ADMIN_PASSWORD` must be set in Render env (else seed fallback `"admin"`).
2. **BLOCKER** — Confirm `SECRET_KEY` set in Render env (app refuses to boot without it in prod — fail-safe working as intended).
3. **RECOMMENDATION** — Set explicit Render start command `gunicorn app:app --workers 1 --timeout 60` (or desired count) + health check path.
4. **RECOMMENDATION** — Point `DATABASE_URL` at Supabase Transaction Pooler; set `RATELIMIT_STORAGE_URI` if workers>1.
5. **RECOMMENDATION** — Verify Supabase backup/PITR enabled.

## Pre-deployment checklist

- [ ] Render env: `SECRET_KEY`, `DATABASE_URL` (pooler), `SUPABASE_*`, `DEFAULT_ADMIN_EMAIL`, `DEFAULT_ADMIN_PASSWORD` (strong), `FLASK_ENV=production` optional (RENDER auto-detected)
- [ ] Start command = gunicorn; worker count decided → `DB_POOL_MAX` × workers < Supabase limit
- [ ] `RATELIMIT_STORAGE_URI` if workers > 1
- [ ] Supabase backup confirmed
- [ ] Manual smoke: login each role, one exam submit, one user delete on disposable account
- [ ] `/student/results` fix (2E-2) deployed with this release

## Go/No-Go

**CONDITIONAL GO** — code is deployment-ready (all phases regression-green); go only after env vars above are set on Render and a manual smoke pass succeeds. No code blockers remain.
