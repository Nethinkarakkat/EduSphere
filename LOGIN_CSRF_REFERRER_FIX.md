# CSRF Referer-Check Fix

## Root cause (production-confirmed)
Live POST /login with valid same-session token + cookie returned 400 with body
"The referrer header is missing." — flask_wtf's WTF_CSRF_SSL_STRICT (default True)
requires a Referer header on HTTPS POSTs. Browsers/proxies that strip Referer
fail despite a valid token.

## Change (app.py, +4 lines)
app.config["WTF_CSRF_SSL_STRICT"] = False — set before CSRFProtect(app).
Disables ONLY the Referer requirement; token generation/validation unchanged.

## Tests (+55 lines, tests/test_security_unit.py)
- HTTPS POST, valid token, NO Referer -> 200 (passes CSRF)
- Missing token -> 400; invalid token -> 400
- Config present in app.py source
Suite: 69/69 passed. Diff: only app.py + tests. Not deployed.
