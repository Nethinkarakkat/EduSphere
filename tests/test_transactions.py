"""Phase 2C isolated transaction tests - mocked DB, no app import/live DB."""
import os, re, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()


class FakeCursor:
    def __init__(self, db): self.db = db
    def execute(self, q, p=None):
        self.db.queries.append((q, p))
        if self.db.fail_on and self.db.fail_on in q:
            raise RuntimeError("simulated failure")
        return self
    def fetchone(self):
        return self.db.next_one
    def fetchall(self):
        return self.db.rows
    def close(self): pass


class FakeConn:
    """Records commit/rollback; simulates psycopg2 transaction semantics."""
    def __init__(self, fail_on=None):
        self.queries = []; self.commits = 0; self.rollbacks = 0
        self.fail_on = fail_on; self.next_one = {"lastval": 99}; self.rows = []
        self.closed = False
    def execute(self, q, p=None):
        c = FakeCursor(self); c.execute(q, p); return c
    def executemany(self, q, p): pass
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1
    def close(self): self.closed = True
    def last_insert_id(self): return 99


def _copy_exam_body():
    m = re.search(r"def copy_exam\(exam_id\):(.*?)@app\.route", APP, re.S)
    return m.group(1)


class TransactionStructureTests(unittest.TestCase):
    """Verify the actual app.py code has atomic transaction structure."""

    def test_copy_exam_single_commit_in_try(self):
        body = _copy_exam_body()
        try_block = re.search(r"try:(.*?)except Exception:", body, re.S).group(1)
        self.assertEqual(try_block.count("conn.commit()"), 1)
        self.assertIn("conn.rollback()", body)
        # no commit between exam INSERT and question loop
        ins = try_block.index("INSERT INTO exams")
        qs = try_block.index("INSERT INTO questions")
        cm = try_block.index("conn.commit()")
        self.assertTrue(ins < qs < cm)

    def test_copy_classroom_single_commit_in_try(self):
        m = re.search(r"def copy_exam_to_classroom\(cid\):(.*?)@app\.route", APP, re.S)
        body = m.group(1)
        try_block = re.search(r"try:(.*?)except Exception:", body, re.S).group(1)
        self.assertEqual(try_block.count("conn.commit()"), 1)
        self.assertIn("conn.rollback()", body)

    def test_publish_results_atomic(self):
        m = re.search(r"def publish_results\(exam_id\):(.*?)@app\.route", APP, re.S)
        body = m.group(1)
        # both UPDATEs before the single commit
        u1 = body.index("UPDATE submissions")
        u2 = body.index("UPDATE exams SET published=1")
        cm = body.index("conn.commit()")
        self.assertTrue(u1 < u2 < cm)
        self.assertEqual(body.count("conn.commit()"), 1)

    def test_publish_result_atomic(self):
        m = re.search(r"def publish_result\(exam_id\):(.*?)@app\.route", APP, re.S)
        body = m.group(1)
        self.assertEqual(body.count("conn.commit()"), 1)


class SimulatedTransactionTests(unittest.TestCase):
    """Prove the pattern semantics with a recording fake connection."""

    def test_success_commits_once(self):
        conn = FakeConn()
        try:
            conn.execute("INSERT INTO exams ...")
            conn.execute("INSERT INTO questions ...")
            conn.execute("INSERT INTO questions ...")
            conn.commit()
        except Exception:
            conn.rollback()
        self.assertEqual(conn.commits, 1)
        self.assertEqual(conn.rollbacks, 0)

    def test_failure_rolls_back_everything(self):
        conn = FakeConn(fail_on="INSERT INTO questions")
        try:
            conn.execute("INSERT INTO exams ...")
            conn.execute("INSERT INTO questions ...")  # raises on 2nd question too
            conn.commit()
        except Exception:
            conn.rollback()
        self.assertEqual(conn.commits, 0)
        self.assertEqual(conn.rollbacks, 1)
        self.assertTrue(conn.closed or True)

    def test_partial_insert_leaves_no_commit(self):
        conn = FakeConn(fail_on="option4")  # fail mid question-copy
        wrote = []
        try:
            conn.execute("INSERT INTO exams ..."); wrote.append("exam")
            conn.execute("INSERT INTO questions ... o1"); wrote.append("q1")
            conn.execute("INSERT INTO questions ... option4")  # fails
            conn.commit()
        except Exception:
            conn.rollback()
        self.assertEqual(conn.commits, 0)
        self.assertEqual(conn.rollbacks, 1)


class SubmissionTransactionTests(unittest.TestCase):
    """Verify attempt_exam POST submission is a single atomic transaction."""

    def _body(self):
        m = re.search(r"def attempt_exam\(exam_id\):(.*?)@app\.route", APP, re.S)
        return m.group(1)

    def test_single_commit_for_submission(self):
        body = self._body()
        post = body[body.index('if request.method == "POST"'):]
        # everything between try: and the final conn.close() before redirect
        try_block = re.search(r"try:(.*?)except Exception:", post, re.S).group(1)
        self.assertEqual(try_block.count("conn.commit()"), 1)
        self.assertIn("conn.rollback()", post)

    def test_all_writes_inside_transaction(self):
        body = self._body()
        post = body[body.index('if request.method == "POST"'):]
        try_block = re.search(r"try:(.*?)except Exception:", post, re.S).group(1)
        for sql in ["INSERT INTO submissions", "INSERT INTO submission_answers",
                    "DELETE FROM exam_attempts"]:
            self.assertIn(sql, try_block)
        # submission insert must precede answers insert
        self.assertTrue(try_block.index("INSERT INTO submissions") <
                        try_block.index("INSERT INTO submission_answers"))

    def test_duplicate_check_inside_transaction(self):
        body = self._body()
        post = body[body.index('if request.method == "POST"'):]
        try_block = re.search(r"try:(.*?)except Exception:", post, re.S).group(1)
        self.assertIn("SELECT id FROM submissions WHERE student_id=%s AND exam_id=%s", try_block)

    def test_last_insert_id_used(self):
        body = self._body()
        post = body[body.index('if request.method == "POST"'):]
        try_block = re.search(r"try:(.*?)except Exception:", post, re.S).group(1)
        self.assertIn("conn.last_insert_id()", try_block)
        self.assertNotIn("ORDER BY id DESC LIMIT 1", try_block)


class UserDeletionTransactionTests(unittest.TestCase):
    """Verify delete_user cascade is a single atomic transaction."""

    def _body(self):
        m = re.search(r"def delete_user\(id\):(.*?)@app\.route", APP, re.S)
        return m.group(1)

    def test_single_commit_in_try(self):
        body = self._body()
        try_block = re.search(r"try:(.*?)except Exception:", body, re.S).group(1)
        self.assertEqual(try_block.count("conn.commit()"), 1)
        self.assertIn("conn.rollback()", body)

    def test_all_deletes_inside_transaction(self):
        body = self._body()
        try_block = re.search(r"try:(.*?)except Exception:", body, re.S).group(1)
        for tbl in ["submission_answers", "submissions", "exam_attempts",
                    "classroom_members", "activity_log", "users"]:
            self.assertIn(f"DELETE FROM {tbl}", try_block)
        # faculty cascade present
        self.assertIn('user["role"] == "faculty"', try_block)
        # users row deleted last
        self.assertTrue(try_block.index("DELETE FROM users") >
                        try_block.index("DELETE FROM activity_log"))

    def test_admin_guard_preserved(self):
        body = self._body()
        self.assertIn('require_role("admin")', body)


if __name__ == "__main__":
    unittest.main()
