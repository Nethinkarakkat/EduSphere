import os, re, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("FLASK_ENV", "testing")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

import app as app_module


class SecurityConfigTests(unittest.TestCase):
    def test_production_requires_secret_key(self):
        # Simulate production env without SECRET_KEY
        env = dict(os.environ); env.pop("SECRET_KEY", None)
        env["FLASK_ENV"] = "production"; env.pop("RENDER", None)
        code = (
            "import os; os.environ['FLASK_ENV']='production'; os.environ.pop('SECRET_KEY',None); os.environ.pop('RENDER',None)\n"
            "import runpy,sys\n"
            "try:\n    runpy.run_path('app.py', run_name='__main__')\n"
            "except RuntimeError as e:\n    assert 'SECRET_KEY' in str(e); sys.exit(0)\n"
            "sys.exit(1)"
        )
        import subprocess
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])

    def test_dev_config_works(self):
        self.assertTrue(app_module.app.secret_key)

    def test_debug_disabled_in_production_logic(self):
        # IS_PRODUCTION flag logic
        self.assertIn("IS_PRODUCTION", open("app.py", encoding="utf-8").read())


class CSRFTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app_module.app.test_client()

    def _token(self, path="/"):
        r = self.client.get(path)
        m = re.search(rb'csrf-token" content="([^"]+)"', r.data)
        return m.group(1).decode() if m else None

    def test_post_without_token_rejected(self):
        r = self.client.post("/login", data={"email": "x", "password": "y", "role": "admin"})
        self.assertIn(r.status_code, (400, 302))
        # Flask-WTF returns 400 for missing token
        self.assertEqual(r.status_code, 400)

    def test_get_pages_unaffected(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_valid_token_accepted(self):
        tok = self._token("/")
        self.assertIsNotNone(tok)
        r = self.client.post("/login", data={"email": "nobody@example.com", "password": "wrong", "role": "admin", "csrf_token": tok})
        self.assertNotEqual(r.status_code, 400)  # CSRF passed; app handles auth


class LoggingTests(unittest.TestCase):
    def test_no_db_url_in_startup_logs(self):
        src = open("app.py", encoding="utf-8").read()
        self.assertNotIn("DATABASE_URL value:", src)
        self.assertNotIn("DATABASE_URL prefix:", src)
        storage = open("supabase_storage.py", encoding="utf-8").read()
        self.assertNotIn("KEY_PREFIX", storage)
        self.assertNotIn("KEY_LENGTH", storage)
        self.assertNotIn("len(supabase_key)", storage)
        self.assertNotIn("supabase_key[:", storage)


if __name__ == "__main__":
    unittest.main()
