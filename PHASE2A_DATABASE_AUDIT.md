# Phase 2A — Database Connection & Backend Reliability Audit

Audit-only. No source files modified.

## 1. Current architecture

- `get_db()` (app.py ~L437) returns `DatabaseConnection`, whose `__init__` calls `_connect()` → **`psycopg2.connect(DATABASE_URL, RealDictCursor, connect_timeout=10)` — a brand-new TCP+TLS connection on every call**. SQLite path uses `sqlite3.connect` + WAL.
- ~**101 `get_db()` call sites**, ~224 `conn.close()`, ~69 `conn.commit()`.
- `execute()` returns a raw psycopg2 cursor (`%s` params Postgres / `?` SQLite translation).
- `commit()`/`rollback()`/`close()` are manual; `__enter__`/`__exit__` exist but **routes almost never use `with`**.
- `last_insert_id()` uses `SELECT lastval()` (Postgres session-scoped — OK only while same conn is open).

## 2. Connection-pattern findings

| Problem | Evidence | Impact |
|---|---|---|
| **No pooling — new connection per call** | `_connect()` per `DatabaseConnection()` | Each query pays TCP+TLS+auth (~200–500ms to Supabase). Measured `/student` ≈ **2.6s/request**. Dashboards run many `get_db()` calls per page. |
| **Per-request connection fan-out** | `check_profile_complete()` + `_validate_session_user()` (Phase 1D) each open a conn; routes open their own | Minimum ~3 connections per authenticated request before any page query. |
| **Connection leaks on exceptions** | `conn.close()` is manual; most routes lack try/finally | Any exception between `get_db()` and `close()` leaks a server-side connection until GC/timeout. Under Supabase pooler limits this accumulates. |
| **Cursors never closed** | `execute()` returns cursor; no `cursor.close()` anywhere | Client-side cursors are GC'd, but server resources linger until then; `executemany` same. |
| **`log_activity()` opens a 4th connection per action** | wraps everything in try/except, swallows errors | Extra latency on every logged action; failures are silent (activity gaps). |

## 3. Transaction-safety risks (partial writes)

Multi-write operations **without atomicity guarantees** (rely on implicit commit ordering; a mid-loop exception leaves partial data committed only if an earlier `commit()` ran — psycopg2 default is autocommit-off so uncommitted work rolls back on close, **but** several routes call `commit()` mid-sequence then continue writing):

- **Exam creation + questions** (`add_questions`, `select_questions` loops) — `commit()` inside/after loops; failure mid-loop can leave partial question sets (partially mitigated by later `total_marks` recalc only on success path).
- **`copy_exam` / `copy_exam_to_classroom`** — INSERT exam → `commit()` → loop INSERT questions → `commit()`: **exam row survives even if question copy fails** → empty/partial copied exam.
- **Exam submission (`attempt_exam` POST)** — INSERT submission + loop INSERT `submission_answers` + `exam_attempts` cleanup; verify commit ordering (answers loop commits once at end — mostly OK, but any exception after first commit leaves orphan submission).
- **`publish_results`** — UPDATE submissions loop then UPDATE exams.published — if second fails, results published but exam flag unset (inconsistent state).
- **`delete_user`** — cascade deletes across users/exams/questions/submissions/members/bank (L2297 area) — sequential DELETEs with commits; mid-failure leaves partially deleted user.
- **Archive/restore** — UPDATE flags + related rows; single-statement mostly, lower risk.
- **Classroom membership** — single INSERT, low risk.

`DatabaseConnection.__exit__` auto-commits on success — dangerous if ever used with `with` around read-only blocks, but currently unused.

## 4. Performance bottlenecks (no changes made)

- **Connection-per-query** is the dominant cost (see §2).
- `check_profile_complete()` + `_validate_session_user()` = 2 extra connections **per request** for every authenticated page.
- `log_activity()` = +1 connection per logged action.
- Dashboards (`admin`, `faculty`, `student`) run multiple aggregate queries; activity log and users/activity exports appear **unpaginated** (full-table scans to CSV/PDF).
- `attempt_exam` loads all questions + builds answer maps — fine for typical sizes.
- `student_results`/`faculty_results` use JOIN+GROUP BY subqueries — acceptable; watch on large data.

## 5. Resilience

- `connect_timeout=10` present; **no retry/backoff** — transient Supabase hiccup = immediate 500.
- No stale-connection handling needed today (no pool), but **will be required once pooling** (Supabase idle-timeout kills).
- `_validate_session_user` (Phase 1D) already fails safe on DB errors ✅.
- `log_activity` swallows all exceptions ✅ (won't break requests, but hides failures).
- Pool exhaustion: N/A today; with pool must size per worker × gunicorn workers vs Supabase connection limit (~60 for Nano/Micro; Transaction Pooler raises this).

## 6. Recommended architecture (proposal — NOT implemented)

**`psycopg2.pool.ThreadedConnectionPool`** behind `get_db()`:

- Keep the `DatabaseConnection` facade so all ~101 call sites work unchanged: `get_db()` checks out a pooled conn, `close()` returns it.
- Pool per process: `minconn=1, maxconn=5` per Gunicorn worker (Render typically 1–2 workers → well under Supabase limits; raise via env).
- Use **Supabase Transaction Pooler** (port 6543, `?pgbouncer=true` style URL or session pooler 5432) — prepared-statement-free code already (`%s` params OK; avoid `cursor.execute` with server-side named cursors — none used).
- `connect_timeout=10` retained; add **one retry** on `OperationalError`/`InterfaceError` at checkout (covers stale pooled conns: `conn.closed` check + rollback-before-return).
- `close()` → `pool.putconn(conn)` after `rollback()` (discard uncommitted work — matches today's implicit behavior).
- Keep SQLite path unchanged (dev).
- Later (optional phase): `before_request`/`teardown_request` to guarantee close; consolidate the 3 per-request auth queries into one.

## 7. Files to modify (when approved)

- `app.py` — `DatabaseConnection`/`get_db()` pooling layer only; no route changes needed if facade preserved.
- `requirements.txt` — none (psycopg2-binary already present; `psycopg2.pool` is stdlib-included).
- Optional: `config.py`/env docs for `DATABASE_POOL_*` vars.

## 8. Risks

- **Pool + `lastval()`**: `last_insert_id()` relies on session state — must run on the *same* checked-out connection (it does, since `DatabaseConnection` holds one conn) ✅ but verify no code path calls `get_db()` twice expecting same session.
- **Transaction-mode pooler + prepared statements**: code uses plain `cursor.execute` — safe; must NOT add `PREPARE`/server-side cursors.
- **`conn.commit()` semantics**: pooled conns must `rollback()` on return to avoid leaking open transactions into next checkout.
- **SQLite dev path** must remain untouched.
- Session-validation queries hitting pool during outage → already fail-safe.

## 9. Phased plan

1. **Phase 2B**: implement pool behind `get_db()` facade + retry/stale-check; smoke-test all roles.
2. **Phase 2C**: transaction hardening — wrap multi-write routes in `with get_db() as conn` or explicit try/except+rollback (exam copy, submission, publish, delete_user).
3. **Phase 2D**: performance — consolidate per-request auth lookups, add pagination to activity/users lists, index review.
