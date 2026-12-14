"""
==============================================================================
GÜVENLİK KATMANI BİRİM TESTLERİ (tests/test_security.py)
==============================================================================
`src/security/` altındaki tüm bileşenleri ve fail-fast gizli ayar kontrollerini
izole olarak test eder:
1. 15 dk JWT Access Token üretim, imza/tür/süre doğrulama ve 24 saat Refresh Token
   üretim/SHA-256 hash fonksiyonları.
2. `@require_auth` / `@require_roles` dekoratörleri (401 ve 403 yanıtları).
3. HTTP Güvenlik başlıkları (`nosniff`, `DENY`, `no-referrer`) ve `/api/auth/refresh`,
   `/api/auth/logout` uç noktaları.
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
from src.frontend.auth_state import is_refresh_session_expired, is_token_expired
from src.security.decorators import require_roles
from src.security.headers import register_security_headers
from src.security.jwt_utils import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from src.security.rate_limiter import create_rate_limiter
from src.services.auth_service import AuthService


class TestJwtAndRefreshTokenUtils(unittest.TestCase):
    """Access Token (15 dk) ve Refresh Token (24 saat / SHA-256) yardımcı testleri."""

    def test_create_and_decode_valid_access_token_has_15_min_default_window(self):
        token = create_access_token(user_id=7, username="admin", role="admin")
        claims = decode_access_token(token)

        self.assertEqual(claims["type"], "access")
        self.assertEqual(claims["sub"], "7")
        self.assertEqual(claims["username"], "admin")
        self.assertEqual(claims["role"], "admin")
        self.assertEqual(
            claims["exp"] - claims["iat"],
            SECURITY_CONFIG["jwt_expiration_minutes"] * 60,
        )

    def test_decode_rejects_wrong_type_expired_tampered_and_malformed_tokens(self):
        wrong_type_token = jwt.encode(
            {
                "type": "refresh",
                "sub": "1",
                "username": "admin",
                "role": "admin",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
            },
            SECURITY_CONFIG["jwt_secret_key"],
            algorithm=SECURITY_CONFIG["jwt_algorithm"],
        )
        with self.assertRaises(UnauthorizedError):
            decode_access_token(wrong_type_token)

        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        expired_token = jwt.encode(
            {"type": "access", "sub": "1", "username": "admin", "role": "admin", "exp": past},
            SECURITY_CONFIG["jwt_secret_key"],
            algorithm=SECURITY_CONFIG["jwt_algorithm"],
        )
        with self.assertRaises(UnauthorizedError):
            decode_access_token(expired_token)

        wrong_sig_token = jwt.encode(
            {
                "type": "access",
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

    def test_generate_and_hash_refresh_token_produces_unique_sha256_digests(self):
        raw1, hash1 = generate_refresh_token()
        raw2, hash2 = generate_refresh_token()

        self.assertNotEqual(raw1, raw2)
        self.assertNotEqual(hash1, hash2)
        self.assertEqual(len(hash1), 64)
        self.assertEqual(hash_refresh_token(raw1), hash1)
        self.assertTrue(len(raw1) >= 40)


class TestSecurityGuardsHeadersAndRateLimiter(unittest.TestCase):
    """İzole Flask uygulamasıyla RBAC, Security Headers, Refresh/Logout ve 429 testleri."""

    def _build_isolated_security_app(
        self,
        mock_user_repo=None,
        mock_refresh_repo=None,
    ) -> Flask:
        app = Flask(__name__)
        if mock_user_repo is None:
            mock_user_repo = MagicMock()
            mock_user_repo.get_by_username.return_value = None  # Login 401 dönerek sayacı artırır
        if mock_refresh_repo is None:
            mock_refresh_repo = MagicMock()

        mock_cache = MagicMock()
        mock_cache.is_healthy.return_value = False  # memory:// fallback aktif

        limiter = create_rate_limiter(app=app, cache_client=mock_cache)
        register_security_headers(app)
        app.register_blueprint(
            create_auth_blueprint(
                AuthService(mock_user_repo, mock_refresh_repo),
                limiter,
            )
        )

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

    def test_auth_me_returns_security_headers_and_no_sliding_header(self):
        client = self._build_isolated_security_app().test_client()
        token = create_access_token(2, "analyst", "analyst")

        resp = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["username"], "analyst")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
        self.assertNotIn("X-Refreshed-Token", resp.headers)

    def test_refresh_and_logout_endpoints_rotate_reject_reuse_and_revoke(self):
        raw_refresh, refresh_hash = generate_refresh_token()
        mock_user_repo = MagicMock()
        mock_user_repo.get_by_id.return_value = {
            "user_id": 2,
            "username": "analyst",
            "password_hash": "pbkdf2:...",
            "role": "analyst",
        }

        mock_refresh_repo = MagicMock()
        mock_refresh_repo.get_by_hash.side_effect = [
            {
                "token_id": 10,
                "user_id": 2,
                "token_hash": refresh_hash,
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=45),
                "revoked": False,
            },
            {
                "token_id": 10,
                "user_id": 2,
                "token_hash": refresh_hash,
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=45),
                "revoked": True,
            },
        ]
        mock_refresh_repo.rotate_token.return_value = 11
        mock_refresh_repo.revoke_by_hash.return_value = True

        client = self._build_isolated_security_app(
            mock_user_repo=mock_user_repo,
            mock_refresh_repo=mock_refresh_repo,
        ).test_client()

        # 1. Geçerli refresh -> 200 OK ve yeni Access + Refresh Token
        ok_resp = client.post("/api/auth/refresh", json={"refresh_token": raw_refresh})
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.get_json()
        self.assertEqual(body["expires_in_minutes"], 15)
        self.assertEqual(body["refresh_expires_in_minutes"], 1440)
        self.assertNotEqual(body["refresh_token"], raw_refresh)

        # 2. Eski (revoked) refresh tekrar kullanılırsa -> 401 ve tüm tokenları iptal
        reused_resp = client.post("/api/auth/refresh", json={"refresh_token": raw_refresh})
        self.assertEqual(reused_resp.status_code, 401)
        self.assertEqual(reused_resp.get_json()["error_code"], "UNAUTHORIZED")
        mock_refresh_repo.revoke_all_for_user.assert_called_once_with(2)

        # 3. Logout -> 200 OK ve token revoked=True
        logout_resp = client.post(
            "/api/auth/logout", json={"refresh_token": body["refresh_token"]}
        )
        self.assertEqual(logout_resp.status_code, 200)
        self.assertTrue(logout_resp.get_json()["revoked"])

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

    def test_frontend_token_and_refresh_expiry_helpers(self):
        fresh_token = create_access_token(1, "admin", "admin")
        self.assertFalse(is_token_expired(fresh_token))
        self.assertTrue(is_token_expired(fresh_token, now_ts=time.time() + 1800))
        self.assertTrue(is_token_expired(None))
        self.assertTrue(is_token_expired(""))
        self.assertTrue(is_token_expired("bozuk.token"))

        future_refresh = time.time() + 3600
        self.assertFalse(is_refresh_session_expired(future_refresh))
        self.assertTrue(is_refresh_session_expired(future_refresh, now_ts=future_refresh + 1))
        self.assertTrue(is_refresh_session_expired(None))
        self.assertTrue(is_refresh_session_expired("gecersiz"))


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
