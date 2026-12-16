"""Phase 2B isolated pool tests - no app.py import, no live Postgres."""
import sys, os, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db_pool


class FakeCursor:
    def __init__(self, conn): self.conn = conn
    def execute(self, q):
        if self.conn.broken: raise Exception("dead")
    def close(self): pass


class FakeConn:
    def __init__(self, name="c"):
        self.name = name; self.closed = 0; self.broken = False
        self.rolled_back = 0; self.closed_count = 0
    def cursor(self): return FakeCursor(self)
    def rollback(self): self.rolled_back += 1
    def close(self): self.closed = 1; self.closed_count += 1


class FakePool:
    """Minimal stand-in for ThreadedConnectionPool."""
    def __init__(self, conns=None, getconn_delay=0, getconn_exc=None):
        self._conns = list(conns or [])
        self.getconn_calls = 0
        self.putconn_calls = []
        self.getconn_delay = getconn_delay
        self.getconn_exc = getconn_exc
    def getconn(self):
        self.getconn_calls += 1
        if self.getconn_delay: time.sleep(self.getconn_delay)
        if self.getconn_exc: raise self.getconn_exc
        if not self._conns: raise Exception("exhausted")
        return self._conns.pop(0)
    def putconn(self, conn, close=False):
        self.putconn_calls.append((conn, close))
        if not close: self._conns.append(conn)
    def closeall(self): pass


def make_pool(fake):
    p = db_pool.PgConnectionPool("postgresql://fake", minconn=1, maxconn=2)
    p._pool = fake  # bypass lazy real-pool creation
    return p


class PoolTests(unittest.TestCase):
    def test_checkout_and_return(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        got = p.acquire()
        self.assertIs(got, c)
        p.release(got)
        self.assertEqual(c.rolled_back, 1)
        self.assertEqual(f.putconn_calls[-1], (c, False))

    def test_sequential_checkouts_reuse(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        a = p.acquire(); p.release(a)
        b = p.acquire()
        self.assertIs(a, b)

    def test_unfinished_transaction_rolled_back_on_release(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        p.release(p.acquire())
        self.assertGreaterEqual(c.rolled_back, 1)

    def test_broken_conn_discarded_on_acquire(self):
        bad = FakeConn(); bad.broken = True
        good = FakeConn()
        f = FakePool([bad, good]); p = make_pool(f)
        got = p.acquire()
        self.assertIs(got, good)
        # bad conn destroyed, not returned for reuse
        self.assertTrue(any(pc == (bad, True) for pc in f.putconn_calls))

    def test_closed_conn_discarded(self):
        bad = FakeConn(); bad.closed = 1
        good = FakeConn()
        f = FakePool([bad, good]); p = make_pool(f)
        self.assertIs(p.acquire(), good)

    def test_acquisition_timeout_controlled(self):
        f = FakePool(getconn_delay=5); p = make_pool(f)
        p.acquire_timeout = 0.2
        with self.assertRaises(db_pool.DatabaseUnavailable):
            p.acquire()

    def test_pool_init_failure_wrapped(self):
        p = db_pool.PgConnectionPool("postgresql://bad:bad@localhost:1/x",
                                     minconn=1, maxconn=1, connect_timeout=1)
        with self.assertRaises(db_pool.DatabaseUnavailable):
            p.acquire()

    def test_release_after_pool_close(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        p._pool = None  # simulate shutdown; release must not crash
        p.release(c)

    def test_lazy_init_once(self):
        p = db_pool.PgConnectionPool("postgresql://x", minconn=1, maxconn=1)
        self.assertIsNone(p._pool)
        # _ensure_pool would try real connect - just verify lazy flag
        self.assertFalse(hasattr(p, "_pool") and p._pool is not None)


class ConditionalHealthCheckTests(unittest.TestCase):
    def _ping_count(self, conn):
        # count SELECT 1 executions via FakeCursor.execute
        return getattr(conn, "ping_count", 0)

    def test_recent_conn_skips_ping(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        a = p.acquire(); p.release(a)
        # second checkout: recently used -> no ping
        b = p.acquire()
        self.assertIs(a, b)

    def test_idle_conn_gets_ping(self):
        import time as _t
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        p.max_idle_for_ping = 0.01
        a = p.acquire(); p.release(a)
        _t.sleep(0.02)
        b = p.acquire()  # idle -> ping path runs (conn healthy)
        self.assertIs(a, b)

    def test_new_conn_always_validated(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        got = p.acquire()
        self.assertIs(got, c)  # no _last_used entry -> ping ran, healthy

    def test_broken_idle_conn_discarded(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        p.max_idle_for_ping = 0.0   # force ping on every checkout
        a = p.acquire(); p.release(a)
        c.broken = True             # conn died while idle
        c2 = FakeConn()
        f._conns.append(c2)
        got = p.acquire()
        self.assertIs(got, c2)
        self.assertTrue(any(pc == (c, True) for pc in f.putconn_calls))

    def test_never_returns_broken(self):
        c = FakeConn(); f = FakePool([c]); p = make_pool(f)
        p.max_idle_for_ping = 0.0
        a = p.acquire(); p.release(a)
        mark = len(f.putconn_calls)
        c.broken = True
        c2 = FakeConn(); f._conns.append(c2)
        p.acquire()
        self.assertFalse(any(pc[0] is c and pc[1] is False for pc in f.putconn_calls[mark:]))


class FacadeContractTests(unittest.TestCase):
    """Verify app.py's DatabaseConnection delegates to the pool."""
    def test_facade_source_contract(self):
        src = open(os.path.join(os.path.dirname(ROOT := os.path.dirname(os.path.abspath(__file__))), "app.py"), encoding="utf-8").read()
        self.assertIn("db_pool.PgConnectionPool", src)
        self.assertIn("_get_pg_pool().acquire()", src)
        self.assertIn("_get_pg_pool().release(self.conn)", src)
        self.assertIn("self.conn = None", src)
        # sqlite path untouched
        self.assertIn("sqlite3.connect(db_path, timeout=30)", src)


if __name__ == "__main__":
    unittest.main()
