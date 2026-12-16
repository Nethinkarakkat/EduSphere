"""Isolated security tests - no app.py import, no DB/Supabase required."""
import os, re, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CSRFProtectBehaviorTests(unittest.TestCase):
    """Validate flask-wtf CSRFProtect semantics on a bare Flask app."""

    @classmethod
    def setUpClass(cls):
        from flask import Flask, render_template_string
        from flask_wtf.csrf import CSRFProtect
        app = Flask(__name__)
        app.secret_key = "unit-test-key"
        CSRFProtect(app)

        def _form():
            return render_template_string(
                '<form method="post"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"></form>')

        def _ok():
            return "ok"

        app.add_url_rule("/form", view_func=_form)
        app.add_url_rule("/post", methods=["POST"], view_func=_ok)
        app.add_url_rule("/get", view_func=_ok)
        cls.client = app.test_client()

    def _token(self):
        return re.search(rb'csrf_token" value="([^"]+)"', self.client.get("/form").data).group(1).decode()

    def test_post_without_token_400(self):
        self.assertEqual(self.client.post("/post").status_code, 400)

    def test_post_with_token_200(self):
        r = self.client.post("/post", data={"csrf_token": self._token()})
        self.assertEqual(r.status_code, 200)

    def test_get_unaffected(self):
        self.assertEqual(self.client.get("/get").status_code, 200)

    def test_header_token_accepted(self):
        r = self.client.post("/post", headers={"X-CSRFToken": self._token()})
        self.assertEqual(r.status_code, 200)


class SourceHygieneTests(unittest.TestCase):
    def test_no_credential_logging(self):
        app_src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        for bad in ["DATABASE_URL value:", "DATABASE_URL prefix:", "traceback.print_exc()"]:
            self.assertNotIn(bad, app_src)
        st_src = open(os.path.join(ROOT, "supabase_storage.py"), encoding="utf-8").read()
        for bad in ["KEY_PREFIX", "KEY_LENGTH", "supabase_key[:", "len(supabase_key)", "repr(supabase_url)"]:
            self.assertNotIn(bad, st_src)

    def test_secret_key_enforcement_present(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertIn("IS_PRODUCTION", src)
        self.assertIn('SECRET_KEY environment variable is required in production', src)
        self.assertNotIn('os.environ.get("SECRET_KEY", "dev-fallback-key")', src)

    def test_debug_gated_by_production(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertIn("debug=(not IS_PRODUCTION", src)
        self.assertNotIn("app.run(debug=True)", src)

    def test_csrf_protect_installed(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertIn("CSRFProtect(app)", src)

    def test_all_post_forms_have_token(self):
        import glob
        missing = []
        for p in glob.glob(os.path.join(ROOT, "templates", "**", "*.html"), recursive=True):
            s = open(p, encoding="utf-8").read()
            for m in re.finditer(r"<form\b[^>]*>", s, re.I):
                if re.search(r'method\s*=\s*["\']?post', m.group(0), re.I):
                    if "csrf_token" not in s[m.end():m.end()+400]:
                        missing.append(p)
        self.assertEqual(missing, [])

    def test_meta_token_on_js_post_pages(self):
        for p in ["templates/components/base.html", "templates/student/attempt_exam.html"]:
            s = open(os.path.join(ROOT, p), encoding="utf-8").read()
            self.assertIn('name="csrf-token"', s, p)


if __name__ == "__main__":
    unittest.main()


class LoginCSRFFlowTests(unittest.TestCase):
    """Regression: login form must render a usable CSRF token and the
    auth pages must not be browser-cached (stale token-less HTML caused
    the production 'CSRF token is missing' 400)."""

    def test_login_template_has_token_field(self):
        src = open(os.path.join(ROOT, "templates/auth/login.html"), encoding="utf-8").read()
        self.assertIn('name="csrf_token"', src)
        self.assertIn('name="csrf-token"', src)  # meta for fetch interceptor

    def test_no_store_on_auth_pages(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertIn("_no_store_auth_pages", src)
        self.assertIn('"no-store"', src)
        self.assertIn('"/complete_profile"', src)


class CSRFSslStrictTests(unittest.TestCase):
    """Regression: HTTPS POSTs without Referer must pass CSRF validation
    (production 'referrer header is missing' 400)."""

    def _app(self):
        from flask import Flask, session
        from flask_wtf.csrf import CSRFProtect, generate_csrf
        a = Flask(__name__)
        a.secret_key = "test"
        a.config["WTF_CSRF_SSL_STRICT"] = False   # mirrors app.py fix
        CSRFProtect(a)

        @a.route("/set", methods=["GET"])
        def set_tok():
            return generate_csrf()

        @a.route("/post", methods=["POST"])
        def post():
            return "ok"

        return a

    def test_https_post_no_referer_valid_token(self):
        a = self._app(); c = a.test_client()
        with c.session_transaction() as s:
            pass
        # get token via GET (sets session cookie)
        with a.test_request_context():
            pass
        r = c.get("/set")
        tok = r.get_data(as_text=True)
        # simulate HTTPS POST with NO Referer header
        r2 = c.post("/post", data={"csrf_token": tok},
                    environ_overrides={"wsgi.url_scheme": "https"})
        self.assertEqual(r2.status_code, 200)

    def test_missing_token_still_400(self):
        a = self._app(); c = a.test_client()
        c.get("/set")
        r = c.post("/post", data={},
                   environ_overrides={"wsgi.url_scheme": "https"})
        self.assertEqual(r.status_code, 400)

    def test_invalid_token_still_400(self):
        a = self._app(); c = a.test_client()
        c.get("/set")
        r = c.post("/post", data={"csrf_token": "bogus"},
                   environ_overrides={"wsgi.url_scheme": "https"})
        self.assertEqual(r.status_code, 400)

    def test_config_present_in_app(self):
        src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
        self.assertIn('app.config["WTF_CSRF_SSL_STRICT"] = False', src)
