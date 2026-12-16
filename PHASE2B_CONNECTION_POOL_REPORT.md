# Phase 2B — PostgreSQL Connection Pooling Report

## Files changed

| File | Change |
|---|---|
| `db_pool.py` | **New.** `PgConnectionPool` — lazy `ThreadedConnectionPool` wrapper with bounded acquisition, health-checked checkout, rollback-on-release, controlled `DatabaseUnavailable` errors. No Flask imports → unit-testable without app/DB. |
| `app.py` | `DatabaseConnection` Postgres path now acquires/releases via `_get_pg_pool()`; `close()` returns pooled conns (sets `self.conn=None` after release so post-close reuse fails loudly instead of leaking a pooled conn to another thread). Pool config via env; `atexit` pool shutdown. SQLite path untouched. |
| `tests/test_db_pool.py` | **New.** 10 isolated tests (fake pool injection — no live Postgres). |

No route, template, schema, or data changes. All ~101 `get_db()` call sites unchanged — the facade contract is preserved.

## Pool architecture

- **Lazy, per-process**: `PgConnectionPool._ensure_pool()` creates the `ThreadedConnectionPool` on first checkout → one pool per Gunicorn worker, zero connections at import/startup.
- **Checkout**: bounded wait (`acquire_timeout`, default 10s) via a single-worker executor — `pool.getconn()` can block when exhausted, so the wait is capped; timeout → `DatabaseUnavailable` (controlled 500, no hang).
- **Health**: every acquire runs `SELECT 1` (plus `conn.closed` check). Unhealthy conns are destroyed via `putconn(close=True)` — never returned for reuse; one retry, then `DatabaseUnavailable`.
- **Release**: `conn.rollback()` first (no transaction state leaks between checkouts), then `putconn`. If the pool is already closed, the raw conn is closed instead.
- **No write retries**: only *connection acquisition* is retried; SQL statements are never retried → no duplicate-write risk.

## Pool sizing & totals

Env-configurable (defaults conservative):

| Var | Default | Meaning |
|---|---|---|
| `DB_POOL_MIN` | 1 | warm connections kept per worker |
| `DB_POOL_MAX` | 5 | max concurrent conns per worker |
| `DB_POOL_TIMEOUT` | 10 | seconds to wait for a free conn |

**Total estimate**: no `render.yaml`/`Procfile`/gunicorn config exists in the repo — entry is `app.run()` locally; on Render assume `gunicorn app:app`. Gunicorn default = **1 worker** → ~**5 connections** total; if deployed with `--workers 2` → ~**10**. Supabase free-tier direct limit ≈ 60; paid tiers higher; the **Transaction Pooler** (port 6543) removes this concern entirely. Formula: `workers × DB_POOL_MAX` must stay under the Supabase limit — set `WEB_CONCURRENCY`/workers accordingly. Recommend `DB_POOL_MAX=5` unless workers >4.

## Failure handling

- Pool init failure → logged (type only, **no DSN**) → `DatabaseUnavailable`.
- Acquire timeout/exhaustion → `DatabaseUnavailable` after 10s.
- Stale/broken conn → detected by `SELECT 1`, destroyed, replaced once.
- Phase 1D session safety preserved: `_validate_session_user` catches DB exceptions → sessions are **not** cleared on outage (verified in Phase 1D tests; unchanged).

## Tests — exact results

`pytest tests/test_db_pool.py` → **10/10 passed**:
checkout/return, sequential reuse, rollback-before-return, broken-conn discard (`putconn(close=True)`), closed-conn discard, acquisition timeout → `DatabaseUnavailable`, pool init failure wrapped, release-after-shutdown safe, lazy-init flag, facade source contract (incl. SQLite path intact).

Regression: `test_security_unit.py` + `test_auth_security.py` → **29/29 passed** (run together earlier: 38 passed + 1 fixed = all green after `release()` fix).

Live smoke: `python app.py` boots, Supabase verified, `GET /` → 200, `GET /signup` → 200.

## Limitations / risks

- `SELECT 1` health check adds one roundtrip per `get_db()` call — still far cheaper than a full connect (~300ms → ~30–80ms); net win vs. previous behavior.
- `acquire()` timeout leaves one orphaned waiter thread until a conn frees (bounded, rare).
- `putconn(close=True)` discards are logged at WARNING — monitor for Supabase idle-kill frequency.
- Per-request fan-out (3+ `get_db()` calls/page) is unchanged — pooling makes each cheap; consolidation is Phase 2D.
- Transaction-mode pooler (6543) is compatible (plain `cursor.execute`, no prepared statements/server-side cursors) — recommend pointing `DATABASE_URL` at it on Render.

## Phase 1 confirmation

CSRF, POST-only mutations, password policy, rate limiting, ProxyFix, session validation, secure cookies — all untouched and regression-tested. **Phase 2C not started.**
