"""
==============================================================================
CONTROLLER, GLOBAL HATA YAKALAYICI VE API CLIENT TESTLERİ (tests/test_controllers.py)
==============================================================================
1. Flask REST API uç noktalarının parametre doğrulamalarını (çoklu `errors[]`),
   400/401/403/404/405 HTTP hata dönüşümlerini (`ErrorResponseDTO`) test eder.
2. `/api/health` uç noktasının UP (200), DEGRADED (200) ve DOWN (503) durumlarını
   izole bağımlılıklarla doğrular.
3. Frontend `ChurnApiClient` sınıfının 401 otomatik `/refresh` ve `/logout` akışlarını test eder.
==============================================================================
"""

from datetime import date
import unittest
from unittest.mock import MagicMock

from flask import Flask

from app import create_app
from src.controllers.customer_controller import create_customer_blueprint
from src.exceptions.error_handlers import register_global_error_handlers
from src.frontend.api_client import ChurnApiClient
from src.frontend.date_picker import (
    calculate_age,
    clamp_year_month,
    get_decade_years,
    get_valid_dob_bounds,
)
from src.security.headers import register_security_headers
from src.security.jwt_utils import create_access_token


class TestCustomerControllersAndErrorHandlers(unittest.TestCase):
    """Flask controller doğrulaması, RBAC ve Global Exception Handler testleri."""

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        cls.admin_headers = {
            "Authorization": f"Bearer {create_access_token(1, 'admin', 'admin')}"
        }
        cls.analyst_headers = {
            "Authorization": f"Bearer {create_access_token(2, 'analyst', 'analyst')}"
        }

    def test_risky_customers_rejects_non_numeric_query_params(self):
        resp = self.client.get("/api/customers/risky?page=abc", headers=self.admin_headers)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error_code"], "VALIDATION_ERROR")

    def test_all_customers_rejects_invalid_pagination_params(self):
        resp_bad_page = self.client.get("/api/customers?page=abc", headers=self.admin_headers)
        self.assertEqual(resp_bad_page.status_code, 400)
        self.assertEqual(resp_bad_page.get_json()["error_code"], "VALIDATION_ERROR")

        resp_bad_limit = self.client.get("/api/customers?limit=0", headers=self.admin_headers)
        self.assertEqual(resp_bad_limit.status_code, 400)
        self.assertEqual(resp_bad_limit.get_json()["error_code"], "VALIDATION_ERROR")

    def test_all_customers_rejects_invalid_risk_range_params(self):
        resp_non_num = self.client.get("/api/customers?min_risk=abc", headers=self.admin_headers)
        self.assertEqual(resp_non_num.status_code, 400)
        self.assertEqual(resp_non_num.get_json()["error_code"], "VALIDATION_ERROR")

        resp_inverted = self.client.get(
            "/api/customers?min_risk=0.8&max_risk=0.3", headers=self.admin_headers
        )
        self.assertEqual(resp_inverted.status_code, 400)
        self.assertEqual(resp_inverted.get_json()["error_code"], "VALIDATION_ERROR")

        resp_out_of_bounds = self.client.get("/api/customers?max_risk=1.5", headers=self.admin_headers)
        self.assertEqual(resp_out_of_bounds.status_code, 400)
        self.assertEqual(resp_out_of_bounds.get_json()["error_code"], "VALIDATION_ERROR")

    def test_all_customers_returns_multiple_errors_at_once(self):
        resp = self.client.get(
            "/api/customers?page=abc&limit=0&min_risk=2.0", headers=self.admin_headers
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertEqual(body["error_code"], "VALIDATION_ERROR")
        self.assertEqual(len(body["errors"]), 3)
        error_fields = {item["field"] for item in body["errors"]}
        self.assertEqual(error_fields, {"page", "limit", "min_risk"})

    def test_all_customers_rejects_invalid_risk_level(self):
        resp = self.client.get("/api/customers?risk_level=critical", headers=self.admin_headers)
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertEqual(body["error_code"], "VALIDATION_ERROR")
        self.assertEqual(body["errors"][0]["field"], "risk_level")

    def test_history_rejects_invalid_pagination_params(self):
        resp = self.client.get(
            "/api/customers/1/history?page=0&limit=500", headers=self.admin_headers
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertEqual(body["error_code"], "VALIDATION_ERROR")
        error_fields = {item["field"] for item in body["errors"]}
        self.assertEqual(error_fields, {"page", "limit"})

    def test_lookup_rejects_invalid_tc_and_dual_params(self):
        resp_invalid = self.client.get(
            "/api/customers/lookup?tc_no=123", headers=self.analyst_headers
        )
        self.assertEqual(resp_invalid.status_code, 400)

        resp_both = self.client.get(
            "/api/customers/lookup?tc_no=48291038472&customer_id=1",
            headers=self.analyst_headers,
        )
        self.assertEqual(resp_both.status_code, 400)

    def test_post_empty_body_returns_400_not_500(self):
        resp = self.client.post(
            "/api/customers",
            data="",
            content_type="application/json",
            headers=self.admin_headers,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error_code"], "BUSINESS_VALIDATION_ERROR")

    def test_update_misspelled_field_returns_400_validation_error(self):
        resp = self.client.put(
            "/api/customers/1",
            json={"balans": 5000},
            content_type="application/json",
            headers=self.admin_headers,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error_code"], "VALIDATION_ERROR")

    def test_protected_endpoint_without_token_returns_401(self):
        resp = self.client.get("/api/customers")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error_code"], "UNAUTHORIZED")

    def test_protected_endpoint_with_invalid_token_returns_401(self):
        resp = self.client.get(
            "/api/customers",
            headers={"Authorization": "Bearer bozuk.token.degeri"},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error_code"], "UNAUTHORIZED")

    def test_analyst_cannot_create_update_delete_or_rescore_returns_403(self):
        for method, path, body in [
            ("post", "/api/customers", {}),
            ("put", "/api/customers/1", {"balance": 100.0}),
            ("delete", "/api/customers/1", None),
            ("post", "/api/customers/1/predict", None),
            ("post", "/api/customers/predict-all", None),
        ]:
            resp = getattr(self.client, method)(
                path,
                json=body,
                headers=self.analyst_headers,
            )
            self.assertEqual(resp.status_code, 403, f"Beklenen 403 -> {method.upper()} {path}")
            self.assertEqual(resp.get_json()["error_code"], "FORBIDDEN")

    def test_unknown_route_returns_404_and_wrong_method_returns_405(self):
        resp_404 = self.client.get("/api/olmayan-endpoint")
        self.assertEqual(resp_404.status_code, 404)
        self.assertEqual(resp_404.get_json()["error_code"], "ENDPOINT_NOT_FOUND")

        resp_405 = self.client.delete("/api/health")
        self.assertEqual(resp_405.status_code, 405)
        self.assertEqual(resp_405.get_json()["error_code"], "METHOD_NOT_ALLOWED")

    def test_openapi_spec_exposes_bearer_auth_refresh_logout_and_financial_caps(self):
        resp = self.client.get("/api/openapi.json")
        self.assertEqual(resp.status_code, 200)
        spec = resp.get_json()

        self.assertEqual(spec["openapi"], "3.1.0")
        self.assertIn("BearerAuth", spec["components"]["securitySchemes"])
        self.assertNotIn("headers", spec["components"])
        self.assertIn("/api/auth/refresh", spec["paths"])
        self.assertIn("/api/auth/logout", spec["paths"])
        self.assertIn("RefreshTokenRequestDTO", spec["components"]["schemas"])
        self.assertIn("LogoutResponseDTO", spec["components"]["schemas"])

        create_props = spec["components"]["schemas"]["CustomerCreateRequestDTO"]["properties"]
        self.assertEqual(create_props["balance"]["maximum"], 100_000_000.0)
        self.assertEqual(create_props["estimated_salary"]["maximum"], 50_000_000.0)

        login_example = spec["paths"]["/api/auth/login"]["post"]["requestBody"]["content"][
            "application/json"
        ]["example"]
        self.assertNotEqual(login_example["password"], "Admin123!")


class TestHealthEndpointStatesAndApiClient(unittest.TestCase):
    """İzole Flask Blueprint ile /api/health durumları ve ChurnApiClient testleri."""

    def _build_health_client(self, db_ok: bool, ml_ok: bool, redis_ok: bool):
        app = Flask(__name__)
        mock_service = MagicMock()
        mock_churn = MagicMock()
        mock_churn.is_ready.return_value = ml_ok
        mock_churn.threshold = 0.6248
        mock_repo = MagicMock()
        mock_repo.check_health.return_value = db_ok
        mock_cache = MagicMock()
        mock_cache.is_healthy.return_value = redis_ok

        register_security_headers(app)
        app.register_blueprint(
            create_customer_blueprint(mock_service, mock_churn, mock_repo, mock_cache)
        )
        register_global_error_handlers(app)
        return app.test_client()

    def test_health_up_degraded_and_down_states(self):
        # 1. UP (DB + ML + Redis açık)
        up_resp = self._build_health_client(True, True, True).get("/api/health")
        self.assertEqual(up_resp.status_code, 200)
        self.assertEqual(up_resp.get_json()["status"], "UP")
        self.assertNotIn("X-Refreshed-Token", up_resp.headers)

        # 2. DEGRADED (Redis kapalı ama DB + ML açık -> 200)
        deg_resp = self._build_health_client(True, True, False).get("/api/health")
        self.assertEqual(deg_resp.status_code, 200)
        self.assertEqual(deg_resp.get_json()["status"], "DEGRADED")

        # 3. DOWN (DB kapalı -> 503)
        down_resp = self._build_health_client(False, True, True).get("/api/health")
        self.assertEqual(down_resp.status_code, 503)
        self.assertEqual(down_resp.get_json()["status"], "DOWN")

    def test_api_client_auto_refreshes_on_401_and_retries_once(self):
        captured = []
        client = ChurnApiClient(
            base_url="http://localhost:5000",
            access_token="eski-access",
            refresh_token="eski-refresh-token-1234567890",
            on_tokens_updated=lambda acc, ref: captured.append((acc, ref)),
        )

        resp_401 = MagicMock()
        resp_401.status_code = 401
        resp_401.json.return_value = {"message": "Oturum doldu"}

        resp_refresh = MagicMock()
        resp_refresh.status_code = 200
        resp_refresh.json.return_value = {
            "access_token": "yeni-access",
            "refresh_token": "yeni-refresh-token-1234567890",
            "refresh_expires_in_minutes": 1440,
        }

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.json.return_value = {"username": "analyst", "role": "analyst"}

        client.session.request = MagicMock(side_effect=[resp_401, resp_refresh, resp_200])

        result = client.get_me()
        self.assertTrue(result.ok)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(client.access_token, "yeni-access")
        self.assertEqual(client.refresh_token, "yeni-refresh-token-1234567890")
        self.assertEqual(
            captured, [("yeni-access", "yeni-refresh-token-1234567890")]
        )
        self.assertEqual(client.session.request.call_count, 3)

    def test_api_client_clears_tokens_when_refresh_fails_401_without_loop(self):
        client = ChurnApiClient(
            base_url="http://localhost:5000",
            access_token="eski-access",
            refresh_token="iptal-edilen-refresh-1234567890",
        )
        resp_401 = MagicMock()
        resp_401.status_code = 401
        resp_401.json.return_value = {"message": "Oturum doldu"}

        resp_refresh_401 = MagicMock()
        resp_refresh_401.status_code = 401
        resp_refresh_401.json.return_value = {"message": "Refresh geçersiz"}

        client.session.request = MagicMock(side_effect=[resp_401, resp_refresh_401])

        result = client.get_me()
        self.assertFalse(result.ok)
        self.assertEqual(result.status_code, 401)
        self.assertIsNone(client.access_token)
        self.assertIsNone(client.refresh_token)
        self.assertEqual(client.session.request.call_count, 2)

    def test_api_client_logout_calls_endpoint_and_clears_tokens(self):
        client = ChurnApiClient(
            base_url="http://localhost:5000",
            access_token="aktif-access",
            refresh_token="aktif-refresh-token-1234567890",
        )
        resp_logout = MagicMock()
        resp_logout.status_code = 200
        resp_logout.json.return_value = {
            "message": "Oturum güvenli şekilde sonlandırıldı.",
            "revoked": True,
        }
        client.session.request = MagicMock(return_value=resp_logout)

        result = client.logout()
        self.assertTrue(result.ok)
        self.assertIsNone(client.access_token)
        self.assertIsNone(client.refresh_token)
        req_kwargs = client.session.request.call_args.kwargs
        self.assertEqual(req_kwargs["method"], "POST")
        self.assertTrue(req_kwargs["url"].endswith("/api/auth/logout"))
        self.assertEqual(
            req_kwargs["json"],
            {"refresh_token": "aktif-refresh-token-1234567890"},
        )


class TestTurkishDatePickerHelpers(unittest.TestCase):
    """Özel Türkçe takvim ve 10'lu yıl seçici yardımcı fonksiyon testleri."""

    def test_get_valid_dob_bounds_rolls_forward_with_calendar_year_and_leap_day(self):
        min_2026, max_2026 = get_valid_dob_bounds(date(2026, 12, 11))
        self.assertEqual(min_2026, date(1926, 1, 1))
        self.assertEqual(max_2026, date(2008, 12, 11))

        min_2027, max_2027 = get_valid_dob_bounds(date(2027, 1, 15))
        self.assertEqual(min_2027, date(1927, 1, 1))
        self.assertEqual(max_2027, date(2009, 1, 15))

        min_leap, max_leap = get_valid_dob_bounds(date(2024, 2, 29))
        self.assertEqual(min_leap, date(1924, 1, 1))
        self.assertEqual(max_leap, date(2006, 2, 28))

    def test_get_decade_years_and_clamp_year_month_and_age(self):
        self.assertEqual(
            get_decade_years(2000),
            [2000, 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009],
        )

        min_dob, max_dob = date(1926, 1, 1), date(2008, 12, 11)
        self.assertEqual(clamp_year_month(1920, 5, min_dob, max_dob), (1926, 1))
        self.assertEqual(clamp_year_month(2010, 3, min_dob, max_dob), (2008, 12))
        self.assertEqual(clamp_year_month(2000, 6, min_dob, max_dob), (2000, 6))

        self.assertEqual(calculate_age(date(2000, 12, 12), date(2026, 12, 11)), 25)
        self.assertEqual(calculate_age(date(2000, 12, 11), date(2026, 12, 11)), 26)


if __name__ == "__main__":
    unittest.main()
