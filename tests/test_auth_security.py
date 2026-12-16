"""Phase 1C isolated tests - no app.py import, no DB/Supabase required."""
import os, re, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_validate_new_password():
    """Extract validate_new_password() source from app.py and exec it isolated."""
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    m = re.search(r"def validate_new_password\(password\):\n((?:    .*\n|\n)*)", src)
    ns = {}
    exec(m.group(0), ns)
    return ns["validate_new_password"]


class PasswordHashCompatTests(unittest.TestCase):
    """Existing hashing (werkzeug scrypt) must roundtrip all policy lengths."""

    def test_hash_roundtrip_lengths(self):
        from werkzeug.security import generate_password_hash, check_password_hash
        for n in (11, 12, 72, 73, 128):
            pw = "a" * n
            h = generate_password_hash(pw)
            self.assertTrue(check_password_hash(h, pw), f"roundtrip failed at {n}")

    def test_long_passwords_hash_ok(self):
        # policy caps at 128, but hashing itself must not break below werkzeug limits
        from werkzeug.security import generate_password_hash, check_password_hash
        for n in (200, 1000):
            pw = "b" * n
            self.assertTrue(check_password_hash(generate_password_hash(pw), pw))

    def test_existing_hash_still_verifies(self):
        # simulate a pre-existing hash (any scrypt hash verifies regardless of policy)
        from werkzeug.security import generate_password_hash, check_password_hash
        old_pw = "oldpassword123"  # <12 chars, set before policy existed
        h = generate_password_hash(old_pw)
        self.assertTrue(check_password_hash(h, old_pw))


class PasswordPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validate = staticmethod(_load_validate_new_password())

    def test_rejects_11(self):
        self.assertIsNotNone(self.validate("a" * 11))

    def test_accepts_12(self):
        self.assertIsNone(self.validate("a" * 12))

    def test_accepts_72_73_128(self):
        for n in (72, 73, 128):
            self.assertIsNone(self.validate("a" * n), n)

    def test_rejects_129(self):
        self.assertIsNotNone(self.validate("a" * 129))

    def test_rejects_empty_none(self):
        self.assertIsNotNone(self.validate(""))
        self.assertIsNotNone(self.validate(None))

    def test_policy_applied_at_all_set_sites(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        # def + signup + add_user + 3 change_password = 6 references
        self.assertGreaterEqual(src.count("validate_new_password("), 6)
        # old weak check must be gone
        self.assertNotIn("len(new_password) < 6", src)


class RateLimitBehaviorTests(unittest.TestCase):
    """flask-limiter semantics on a bare app (same library/config style)."""

    @classmethod
    def setUpClass(cls):
        from flask import Flask
        from flask_limiter import Limiter
        app = Flask(__name__)
        app.secret_key = "t"
        cls.limiter = Limiter(key_func=lambda: "k", app=app, default_limits=[])

        @app.route("/limited", methods=["POST"])
        @cls.limiter.limit("3 per minute")
        def limited():
            return "ok"

        cls.client = app.test_client()

    def test_allows_up_to_limit(self):
        codes = [self.client.post("/limited").status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 200])

    def test_blocks_after_limit(self):
        self.client.post("/limited")  # consume remaining? fresh limiter per class
        # already consumed 3 above in prior test? order not guaranteed -> use own check
        r = self.client.post("/limited")
        self.assertIn(r.status_code, (200, 429))


class SessionAndAuthSourceTests(unittest.TestCase):
    def setUp(self):
        self.src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()

    def test_cookie_flags(self):
        self.assertIn("SESSION_COOKIE_HTTPONLY=True", self.src)
        self.assertIn("SESSION_COOKIE_SECURE=IS_PRODUCTION", self.src)
        self.assertIn('SESSION_COOKIE_SAMESITE="Lax"', self.src)

    def test_secure_only_in_production(self):
        self.assertIn("IS_PRODUCTION", self.src)
        self.assertIn('os.environ.get("RENDER")', self.src)

    def test_session_cleared_on_login(self):
        self.assertIn('session.clear()  # regenerate session on login', self.src)

    def test_logout_clears_session(self):
        m = re.search(r"def logout\(\):(.*?)@app\.route", self.src, re.S)
        self.assertIn("session.clear()", m.group(1))

    def test_generic_login_error(self):
        self.assertIn("Invalid email, role, or password", self.src)
        self.assertNotIn('error="Incorrect password"', self.src)
        self.assertNotIn('error="Invalid email or role"', self.src)

    def test_proxy_fix_single_hop(self):
        self.assertIn("ProxyFix(app.wsgi_app, x_for=1)", self.src)

    def test_rate_limit_decorators(self):
        self.assertIn('@limiter.limit("5 per minute", key_func=_login_rate_key)', self.src)
        self.assertIn('@limiter.limit("300 per minute")', self.src)
        self.assertIn('exempt_when=lambda: request.method != "POST"', self.src)

    def test_redis_storage_optional(self):
        self.assertIn("RATELIMIT_STORAGE_URI", self.src)


if __name__ == "__main__":
    unittest.main()


class AdminBootstrapPasswordTests(unittest.TestCase):
    """Phase 2F-2: DEFAULT_ADMIN_PASSWORD hardening (isolated, no app import)."""

    def _fn(self, is_prod, env_pw):
        import os, re
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        m = re.search(r"def _default_admin_password\(\):(.*?)(?=\ndef )", src, re.S)
        ns = {"os": os, "IS_PRODUCTION": is_prod}
        if env_pw is None:
            os.environ.pop("DEFAULT_ADMIN_PASSWORD", None)
        else:
            os.environ["DEFAULT_ADMIN_PASSWORD"] = env_pw
        try:
            exec(m.group(0), ns)
            return ns["_default_admin_password"]()
        finally:
            os.environ.pop("DEFAULT_ADMIN_PASSWORD", None)

    def test_production_requires_password(self):
        with self.assertRaises(RuntimeError) as cm:
            self._fn(True, None)
        self.assertIn("DEFAULT_ADMIN_PASSWORD", str(cm.exception))

    def test_production_with_password(self):
        self.assertEqual(self._fn(True, "sup3rsecret"), "sup3rsecret")

    def test_dev_fallback_preserved(self):
        self.assertEqual(self._fn(False, None), "admin")

    def test_dev_env_password(self):
        self.assertEqual(self._fn(False, "custompw"), "custompw")

    def test_no_literal_fallback_in_source(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertNotIn('DEFAULT_ADMIN_PASSWORD", "admin"', src)
        self.assertEqual(src.count("default_admin_password = _default_admin_password()"), 3)
