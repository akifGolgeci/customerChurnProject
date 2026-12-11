"""
==============================================================================
GÜVENLİK KATMANI BİRİM TESTLERİ (tests/test_security.py)
==============================================================================
`src/security/` altındaki tüm bileşenleri ve fail-fast gizli ayar kontrollerini
izole olarak test eder:
1. JWT üretim, imza/süre doğrulama ve Sliding Session + 120 dk mutlak tavan.
2. `@require_auth` / `@require_roles` dekoratörleri (401 ve 403 yanıtları).
3. Güvenlik başlıkları (`nosniff`, `DENY`, `no-referrer`) ve `X-Refreshed-Token`.
4. Rate Limiter (`POST /api/auth/login` 10/dk sınırında HTTP 429).
5. `_require_env` fail-fast ortam değişkeni kontrolü.
==============================================================================
"""

from datetime import datetime, timedelta, timezone
import time
import unittest
from unittest.mock import MagicMock, patch

from flask import Flask, jsonify
import jwt

from src.config.db_config import _require_env as _require_db_env
from src.config.security_config import SECURITY_CONFIG, _require_env as _require_sec_env
from src.controllers.auth_controller import create_auth_blueprint
from src.exceptions.error_handlers import register_global_error_handlers
from src.exceptions.exceptions import UnauthorizedError
from src.frontend.auth_state import is_token_expired
from src.security.decorators import require_roles
from src.security.headers import register_security_headers
from src.security.jwt_utils import (
    create_access_token,
    decode_access_token,
    maybe_refresh_token,
)
from src.security.rate_limiter import create_rate_limiter
from src.services.auth_service import AuthService


class TestJwtAndSlidingSession(unittest.TestCase):
    """JWT üretme, çözme, bozuk/süresi dolmuş token reddi ve kayan oturum testleri."""

    def test_create_and_decode_valid_token(self):
        token = create_access_token(user_id=7, username="admin", role="admin")
        claims = decode_access_token(token)

        self.assertEqual(claims["sub"], "7")
        self.assertEqual(claims["username"], "admin")
        self.assertEqual(claims["role"], "admin")
        self.assertIn("session_start", claims)
        self.assertIn("exp", claims)

    def test_decode_rejects_expired_tampered_and_malformed_tokens(self):
        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        expired_token = jwt.encode(
            {"sub": "1", "username": "admin", "role": "admin", "exp": past},
            SECURITY_CONFIG["jwt_secret_key"],
            algorithm=SECURITY_CONFIG["jwt_algorithm"],
        )
        with self.assertRaises(UnauthorizedError):
            decode_access_token(expired_token)

        wrong_sig_token = jwt.encode(
            {
                "sub": "1",
                "username": "admin",
                "role": "admin",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            "tamper-wrong-secret-key-32-bytes-1234",
            algorithm="HS256",
        )
        with self.assertRaises(UnauthorizedError):
            decode_access_token(wrong_sig_token)

        with self.assertRaises(UnauthorizedError):
            decode_access_token("bozuk.token.degeri")

    def test_sliding_session_caps_exp_at_absolute_timeout_and_stops_refreshing(self):
        abs_minutes = SECURITY_CONFIG["jwt_absolute_timeout_minutes"]
        near_limit_start = int(time.time()) - ((abs_minutes - 5) * 60)
        capped_token = create_access_token(
            2, "analyst", "analyst", session_start=near_limit_start
        )
        claims = decode_access_token(capped_token)
        self.assertLessEqual(claims["exp"], near_limit_start + (abs_minutes * 60))

        expired_abs_start = int(time.time()) - ((abs_minutes + 5) * 60)
        self.assertIsNone(
            maybe_refresh_token(2, "analyst", "analyst", session_start=expired_abs_start)
        )


class TestSecurityGuardsHeadersAndRateLimiter(unittest.TestCase):
    """İzole Flask uygulamasıyla RBAC, Security Headers, Refresh ve 429 Rate Limit testleri."""

    def _build_isolated_security_app(self) -> Flask:
        app = Flask(__name__)
        mock_user_repo = MagicMock()
        mock_user_repo.get_by_username.return_value = None  # Login 401 dönerek rate limit sayacını artırır

        mock_cache = MagicMock()
        mock_cache.is_healthy.return_value = False  # memory:// fallback aktif

        limiter = create_rate_limiter(app=app, cache_client=mock_cache)
        register_security_headers(app)
        app.register_blueprint(create_auth_blueprint(AuthService(mock_user_repo), limiter))

        @app.route("/api/test-admin-only", methods=["GET"])
        @require_roles("admin")
        def admin_only_route():
            return jsonify({"ok": True}), 200

        register_global_error_handlers(app)
        return app

    def test_missing_and_malformed_auth_header_returns_401(self):
        client = self._build_isolated_security_app().test_client()

        for headers in [
            {},
            {"Authorization": "Basic abc123"},
            {"Authorization": "Bearer "},
            {"Authorization": "Bearer bozuk.token"},
        ]:
            resp = client.get("/api/auth/me", headers=headers)
            self.assertEqual(resp.status_code, 401)
            self.assertEqual(resp.get_json()["error_code"], "UNAUTHORIZED")

    def test_require_roles_allows_admin_and_blocks_analyst_with_403(self):
        client = self._build_isolated_security_app().test_client()
        admin_token = create_access_token(1, "admin", "admin")
        analyst_token = create_access_token(2, "analyst", "analyst")

        ok_resp = client.get(
            "/api/test-admin-only",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        self.assertEqual(ok_resp.status_code, 200)

        denied_resp = client.get(
            "/api/test-admin-only",
            headers={"Authorization": f"Bearer {analyst_token}"},
        )
        self.assertEqual(denied_resp.status_code, 403)
        self.assertEqual(denied_resp.get_json()["error_code"], "FORBIDDEN")

    def test_auth_me_returns_security_headers_and_refreshed_token_preserving_session_start(self):
        client = self._build_isolated_security_app().test_client()
        initial_start = int(time.time()) - 300
        old_token = create_access_token(
            2, "analyst", "analyst", session_start=initial_start
        )
        old_claims = decode_access_token(old_token)

        resp = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {old_token}"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["username"], "analyst")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")

        refreshed = resp.headers.get("X-Refreshed-Token")
        self.assertIsNotNone(refreshed)
        new_claims = decode_access_token(refreshed)
        self.assertEqual(new_claims["session_start"], initial_start)
        self.assertGreaterEqual(new_claims["exp"], old_claims["exp"])

    def test_login_rate_limiter_returns_429_after_10_requests(self):
        client = self._build_isolated_security_app().test_client()

        for attempt in range(10):
            resp = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong"},
            )
            self.assertEqual(resp.status_code, 401, f"Deneme {attempt + 1} 401 olmalı")

        blocked = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong"},
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.get_json()["error_code"], "RATE_LIMIT_EXCEEDED")

    def test_frontend_is_token_expired_checks_jwt_exp_without_backend_call(self):
        fresh_token = create_access_token(1, "admin", "admin")
        self.assertFalse(is_token_expired(fresh_token))
        self.assertTrue(is_token_expired(fresh_token, now_ts=time.time() + 7200))
        self.assertTrue(is_token_expired(None))
        self.assertTrue(is_token_expired(""))
        self.assertTrue(is_token_expired("bozuk.token"))


class TestConfigFailFast(unittest.TestCase):
    """Gizli ortam değişkenleri eksik olduğunda fail-fast davranışı testleri."""

    def test_security_and_db_require_env_fail_fast(self):
        for fn in (_require_sec_env, _require_db_env):
            with patch.dict("os.environ", {}, clear=False):
                with self.assertRaises(RuntimeError):
                    fn("MISSING_SECRET_FOR_TEST")

            with patch.dict("os.environ", {"MISSING_SECRET_FOR_TEST": "   "}):
                with self.assertRaises(RuntimeError):
                    fn("MISSING_SECRET_FOR_TEST")

            with patch.dict("os.environ", {"MISSING_SECRET_FOR_TEST": "  guclu-sifre  "}):
                self.assertEqual(fn("MISSING_SECRET_FOR_TEST"), "guclu-sifre")


if __name__ == "__main__":
    unittest.main()
