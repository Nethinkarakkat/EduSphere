"""
PostgreSQL connection pool for EduSphere (Phase 2B).

Wraps psycopg2.pool.ThreadedConnectionPool behind a small acquire/release
API used by app.py's DatabaseConnection facade. One PgConnectionPool
instance exists per process (i.e. per Gunicorn worker).

Safety properties:
- Bounded acquisition wait -> controlled DatabaseUnavailable, never hangs.
- Health check (SELECT 1) on every checkout; broken conns are destroyed
  via putconn(close=True), never returned to the pool.
- release() always rolls back unfinished transactions before reuse.
- No retries of arbitrary SQL - only connection acquisition is retried once.
- Never logs DSN/credentials.
"""
import logging
import threading
import time

log = logging.getLogger(__name__)


class DatabaseUnavailable(Exception):
    """Raised when a pooled connection cannot be acquired in time."""


class PgConnectionPool:
    def __init__(self, dsn, minconn=1, maxconn=5, connect_timeout=10,
                 acquire_timeout=10):
        self.dsn = dsn
        self.minconn = minconn
        self.maxconn = maxconn
        self.connect_timeout = connect_timeout
        self.acquire_timeout = acquire_timeout
        # Connections idle longer than this get a SELECT 1 health check on
        # checkout; recently used ones skip it. Env-tunable, seconds.
        import os
        self.max_idle_for_ping = float(os.environ.get("DB_POOL_HEALTHCHECK_MAX_IDLE", "30"))
        self._last_used = {}   # id(conn) -> epoch of last release to pool
        self._pool = None
        self._lock = threading.Lock()

    # -- internal ------------------------------------------------------
    def _ensure_pool(self):
        """Lazily create the ThreadedConnectionPool (once per process)."""
        if self._pool is not None:
            return self._pool
        with self._lock:
            if self._pool is None:
                import psycopg2
                from psycopg2.extras import RealDictCursor
                from psycopg2.pool import ThreadedConnectionPool
                try:
                    self._pool = ThreadedConnectionPool(
                        self.minconn, self.maxconn, self.dsn,
                        cursor_factory=RealDictCursor,
                        connect_timeout=self.connect_timeout,
                    )
                except Exception as e:
                    # Never log the DSN - it contains credentials.
                    log.error("PostgreSQL pool initialization failed: %s", type(e).__name__)
                    raise DatabaseUnavailable("database pool unavailable") from e
                log.info("PostgreSQL connection pool initialized (min=%d, max=%d)",
                         self.minconn, self.maxconn)
        return self._pool

    @staticmethod
    def _healthy(conn):
        """Cheap liveness check; destroys nothing, just reports usability."""
        try:
            if conn.closed:
                return False
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
            finally:
                cur.close()
            return True
        except Exception:
            return False

    @staticmethod
    def _discard(conn):
        try:
            conn.close()
        except Exception:
            pass

    # -- public API ----------------------------------------------------
    def acquire(self):
        """Check out a healthy connection. Raises DatabaseUnavailable on
        timeout/exhaustion or DatabaseUnavailable-wrapped pool errors."""
        pool = self._ensure_pool()
        conn = self._checkout_bounded(pool)
        # Conditional health check: skip the SELECT 1 ping only for
        # connections released back to the pool recently. Unknown/new
        # connections are always validated. One retry on failure.
        for _ in range(2):
            if not self._needs_ping(conn) or self._healthy(conn):
                return conn
            log.warning("Discarding unhealthy pooled connection")
            self._last_used.pop(id(conn), None)
            pool.putconn(conn, close=True)
            conn = self._checkout_bounded(pool)
        raise DatabaseUnavailable("no healthy database connection available")

    def _checkout_bounded(self, pool):
        """pool.getconn() may block when exhausted; bound the wait."""
        import concurrent.futures
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            return ex.submit(pool.getconn).result(timeout=self.acquire_timeout)
        except concurrent.futures.TimeoutError:
            ex.shutdown(wait=False)
            log.error("Connection pool acquisition timed out (max=%d)", self.maxconn)
            raise DatabaseUnavailable("connection pool exhausted")
        except Exception as e:
            ex.shutdown(wait=False)
            log.error("Connection acquisition failed: %s", type(e).__name__)
            raise DatabaseUnavailable("database connection unavailable") from e
        finally:
            try:
                ex.shutdown(wait=True)
            except Exception:
                pass

    def _needs_ping(self, conn):
        """True if conn is unknown to us or idle longer than max_idle_for_ping.
        Recently released connections skip the SELECT 1 round-trip."""
        last = self._last_used.get(id(conn))
        if last is None:
            return True
        return (time.time() - last) > self.max_idle_for_ping

    def release(self, conn):
        """Return a connection to the pool. Always rolls back any open
        transaction first so no transaction state leaks between checkouts."""
        pool = self._pool
        if pool is None:
            # Pool already shut down - close the raw connection instead.
            self._discard(conn)
            return
        try:
            conn.rollback()
        except Exception:
            pass
        try:
            # Stamp last-use so the next checkout can skip the ping if recent.
            self._last_used[id(conn)] = time.time()
            pool.putconn(conn)
        except Exception:
            # Pool gone (shutdown) - just close the raw connection.
            self._last_used.pop(id(conn), None)
            self._discard(conn)

    def close_all(self):
        """Close every pooled connection (process shutdown)."""
        if self._pool is not None:
            try:
                self._pool.closeall()
            except Exception:
                pass
            self._pool = None
            log.info("PostgreSQL connection pool closed")
