"""
==============================================================================
BİRİM TESTLERİ (tests/test_dtos.py)
==============================================================================
Python'ın yerleşik unittest modülü ile DTO validasyonlarını, kontrol katmanı
query doğrulamasını, finansal truncation davranışını ve ChurnService dinamik
özellik ağırlıklarını test eder.
Çalıştırmak için: python -m unittest discover -s tests -v
==============================================================================
"""

import time
import unittest
from unittest.mock import MagicMock, patch
from pydantic import ValidationError
from werkzeug.security import generate_password_hash

from app import create_app
from src.config.security_config import SECURITY_CONFIG, _require_env
from src.dtos.auth_dto import LoginRequestDTO
from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerUpdateRequestDTO,
)
from src.dtos.prediction_dto import PredictSimulationRequestDTO
from src.exceptions.exceptions import UnauthorizedError
from src.frontend.api_client import ChurnApiClient
from src.security.jwt_utils import (
    create_access_token,
    decode_access_token,
    maybe_refresh_token,
)
from src.services.auth_service import AuthService
from src.services.churn_service import ChurnService
from src.services.customer_service import CustomerService


class TestDTOValidations(unittest.TestCase):
    """DTO doğrulama, whitespace, null, ekstra alan ve truncation testleri."""

    def test_create_dto_valid_turkish_date_and_truncation(self):
        dto = CustomerCreateRequestDTO(
            tc_no=" 48291038472 ",
            first_name="  mehmet   ali  ",
            last_name=" yılmaz ",
            gender=" Male ",
            date_of_birth="20-05-1990",
            city=" istanbul ",
            balance=1234.569,
            estimated_salary=50000.199,
        )
        self.assertEqual(dto.tc_no, "48291038472")
        self.assertEqual(dto.first_name, "Mehmet Ali")
        self.assertEqual(dto.last_name, "Yılmaz")
        self.assertEqual(dto.gender, "Male")
        self.assertEqual(dto.city, "İstanbul")
        self.assertEqual(dto.balance, 1234.56)
        self.assertEqual(dto.estimated_salary, 50000.19)
        self.assertEqual(dto.credit_score, 600)
        self.assertEqual(dto.tenure, 0)

    def test_create_dto_rejects_extra_misspelled_field(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Ahmet",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
                balans=1000.0,
            )

    def test_create_dto_rejects_underage_and_invalid_tc(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="08291038472",
                first_name="Ahmet",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
            )
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Genç",
                last_name="Müşteri",
                gender="Male",
                date_of_birth="01-01-2015",
                city="Ankara",
                estimated_salary=40000.0,
            )

    def test_create_dto_rejects_newline_and_tab_in_name(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Ahmet\nAli",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
            )

    def test_update_dto_rejects_explicit_null_and_extra_field_and_truncates(self):
        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(balance=None)

        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(city="Ankara", balance=None)

        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(balans=500.0)

        valid_update = CustomerUpdateRequestDTO(balance=19.999)
        self.assertEqual(valid_update.balance, 19.99)

    def test_simulation_dto_forbids_extra_fields(self):
        with self.assertRaises(ValidationError):
            PredictSimulationRequestDTO(
                gender="Female",
                city="izmir",
                age=35,
                credit_score=650,
                balance=10000.0,
                tenure=3,
                num_of_products=2,
                is_active_member=True,
                estimated_salary=60000.0,
                extra_field="unexpected",
            )


class TestControllerAndChurnService(unittest.TestCase):
    """Controller query doğrulaması, Global Error Handler ve ChurnService testleri."""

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
        body = resp.get_json()
        self.assertEqual(body["error_code"], "VALIDATION_ERROR")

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

    def test_auth_me_returns_current_user_and_security_headers(self):
        resp = self.client.get("/api/auth/me", headers=self.analyst_headers)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["username"], "analyst")
        self.assertEqual(resp.get_json()["role"], "analyst")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_sliding_session_refreshes_token_and_preserves_session_start(self):
        initial_start = int(time.time()) - 300
        old_token = create_access_token(
            2, "analyst", "analyst", session_start=initial_start
        )
        old_claims = decode_access_token(old_token)

        resp = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {old_token}"},
        )
        self.assertEqual(resp.status_code, 200)
        refreshed = resp.headers.get("X-Refreshed-Token")
        self.assertIsNotNone(refreshed)

        new_claims = decode_access_token(refreshed)
        self.assertEqual(new_claims["session_start"], initial_start)
        self.assertGreaterEqual(new_claims["exp"], old_claims["exp"])

    def test_sliding_session_respects_absolute_timeout_cap(self):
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

    def test_public_health_endpoint_does_not_emit_refreshed_token(self):
        resp = self.client.get("/api/health", headers=self.analyst_headers)
        self.assertIn(resp.status_code, (200, 503))
        self.assertNotIn("X-Refreshed-Token", resp.headers)

    def test_api_client_syncs_refreshed_token_callback(self):
        captured = []
        client = ChurnApiClient(
            base_url="http://localhost:5000",
            access_token="eski-token",
            on_token_refresh=lambda tok: captured.append(tok),
        )
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.headers = {"X-Refreshed-Token": "yeni-taze-token"}
        fake_response.json.return_value = {"username": "analyst", "role": "analyst"}
        client.session.request = MagicMock(return_value=fake_response)

        result = client.get_me()
        self.assertTrue(result.ok)
        self.assertEqual(result.refreshed_token, "yeni-taze-token")
        self.assertEqual(client.access_token, "yeni-taze-token")
        self.assertEqual(captured, ["yeni-taze-token"])

    def test_require_env_raises_runtime_error_when_missing_or_blank(self):
        with patch.dict("os.environ", {}, clear=False):
            with self.assertRaises(RuntimeError):
                _require_env("MISSING_SECRET_FOR_TEST")

        with patch.dict("os.environ", {"MISSING_SECRET_FOR_TEST": "   "}):
            with self.assertRaises(RuntimeError):
                _require_env("MISSING_SECRET_FOR_TEST")

        with patch.dict("os.environ", {"MISSING_SECRET_FOR_TEST": "  guclu-sifre  "}):
            self.assertEqual(_require_env("MISSING_SECRET_FOR_TEST"), "guclu-sifre")

    def test_churn_service_loads_dynamic_feature_importances(self):
        service = ChurnService()
        if service.is_ready():
            self.assertGreater(len(service.feature_importances), 0)
            self.assertIn("num_of_products", service.feature_importances)
            sim_dto = PredictSimulationRequestDTO(
                gender="Female",
                city="Ankara",
                age=48,
                credit_score=610,
                balance=140000.0,
                tenure=5,
                num_of_products=3,
                is_active_member=False,
                estimated_salary=85000.0,
            )
            result = service.simulate_with_chart_data(sim_dto)
            self.assertGreater(result.risk_factors[0].impact_score, 0.0)


class TestCustomerServiceMocked(unittest.TestCase):
    """CustomerService Cache HIT/MISS, Fallback ve Cache Invalidation testleri (Mock ile)."""

    def _sample_row(self):
        return {
            "customer_id": 1,
            "tc_no": "48291038472",
            "first_name": "Ahmet",
            "last_name": "Yılmaz",
            "gender": "Male",
            "date_of_birth": "1990-05-20",
            "age": 36,
            "city": "İstanbul",
            "credit_score": 700,
            "balance": 50000.0,
            "tenure": 3,
            "num_of_products": 2,
            "has_credit_card": True,
            "is_active_member": True,
            "estimated_salary": 80000.0,
            "is_churned": False,
            "predicted_churn": False,
            "churn_probability": 0.15,
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
            "prediction_date": "2026-11-29 12:00:00",
        }

    def test_lookup_cache_hit_skips_repository(self):
        repo = MagicMock()
        cache = MagicMock()
        churn = MagicMock()
        churn.classify_risk_level.return_value = "Düşük Risk"

        cached_payload = {
            **self._sample_row(),
            "latest_prediction": {
                "predicted_churn": False,
                "churn_probability": 0.15,
                "risk_percentage": 15.0,
                "risk_level": "Düşük Risk",
                "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
                "prediction_date": "2026-11-29 12:00:00",
            },
            "data_source": "PostgreSQL",
        }
        cache.get_json.return_value = cached_payload

        service = CustomerService(repo, cache, churn)
        result = service.lookup_customer(tc_no="48291038472")

        self.assertEqual(result.data_source, "Redis Cache")
        repo.get_customer_by_tc.assert_not_called()

    def test_lookup_cache_miss_queries_repo_and_populates_both_keys(self):
        repo = MagicMock()
        cache = MagicMock()
        churn = MagicMock()
        churn.classify_risk_level.return_value = "Düşük Risk"

        cache.get_json.return_value = None
        repo.get_customer_by_tc.return_value = self._sample_row()

        service = CustomerService(repo, cache, churn)
        result = service.lookup_customer(tc_no="48291038472")

        self.assertEqual(result.data_source, "PostgreSQL")
        repo.get_customer_by_tc.assert_called_once_with("48291038472")
        self.assertEqual(cache.set_json.call_count, 2)

    def test_update_customer_repredicts_and_invalidates_cache(self):
        repo = MagicMock()
        cache = MagicMock()
        churn = MagicMock()
        churn.classify_risk_level.return_value = "Yüksek Risk"
        churn.predict_for_customer.return_value = {
            "predicted_churn": True,
            "churn_probability": 0.82,
            "risk_percentage": 82.0,
            "risk_level": "Yüksek Risk",
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
        }

        updated_row = {**self._sample_row(), "balance": 0.0, "predicted_churn": True, "churn_probability": 0.82}
        repo.get_customer_by_id.side_effect = [self._sample_row(), updated_row]

        service = CustomerService(repo, cache, churn)
        dto = CustomerUpdateRequestDTO(balance=0.0)
        result = service.update_customer(1, dto)

        churn.predict_for_customer.assert_called_once()
        repo.update_customer_and_insert_prediction.assert_called_once()
        cache.invalidate_customer.assert_called_once_with(customer_id=1, tc_no="48291038472")
        self.assertTrue(result.customer.latest_prediction.predicted_churn)

    def test_rescore_customer_inserts_prediction_and_invalidates_cache(self):
        repo = MagicMock()
        cache = MagicMock()
        churn = MagicMock()
        churn.classify_risk_level.return_value = "Yüksek Risk"
        churn.predict_for_customer.return_value = {
            "predicted_churn": True,
            "churn_probability": 0.78,
            "risk_percentage": 78.0,
            "risk_level": "Yüksek Risk",
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
        }

        updated_row = {**self._sample_row(), "predicted_churn": True, "churn_probability": 0.78}
        repo.get_customer_by_id.side_effect = [self._sample_row(), updated_row]

        service = CustomerService(repo, cache, churn)
        result = service.rescore_customer(1)

        churn.predict_for_customer.assert_called_once()
        repo.insert_prediction.assert_called_once()
        cache.invalidate_customer.assert_called_once_with(customer_id=1, tc_no="48291038472")
        self.assertEqual(result.customer.latest_prediction.churn_probability, 0.78)

    def test_rescore_all_customers_batch_inserts_and_invalidates_all_cache(self):
        repo = MagicMock()
        cache = MagicMock()
        churn = MagicMock()

        repo.get_all_customers_for_scoring.return_value = [
            {
                "customer_id": 1,
                "gender": "Male",
                "city": "İstanbul",
                "age": 36,
                "credit_score": 700,
                "balance": 50000.0,
                "tenure": 4,
                "num_of_products": 2,
                "is_active_member": True,
                "estimated_salary": 80000.0,
            },
            {
                "customer_id": 2,
                "gender": "Female",
                "city": "Ankara",
                "age": 48,
                "credit_score": 590,
                "balance": 120000.0,
                "tenure": 3,
                "num_of_products": 3,
                "is_active_member": False,
                "estimated_salary": 90000.0,
            },
        ]
        churn.predict_batch.return_value = [
            {"customer_id": 1, "predicted_churn": False, "churn_probability": 0.12, "model_version": "v4.0"},
            {"customer_id": 2, "predicted_churn": True, "churn_probability": 0.85, "model_version": "v4.0"},
        ]
        repo.bulk_insert_predictions.return_value = 2
        cache.invalidate_all_customers.return_value = 5

        service = CustomerService(repo, cache, churn)
        result = service.rescore_all_customers()

        churn.predict_batch.assert_called_once()
        repo.bulk_insert_predictions.assert_called_once()
        cache.invalidate_all_customers.assert_called_once()
        self.assertEqual(result.total_scored, 2)
        self.assertEqual(result.risky_count, 1)

    def test_auth_service_login_success_and_wrong_password(self):
        user_repo = MagicMock()
        user_repo.get_by_username.return_value = {
            "user_id": 1,
            "username": "admin",
            "password_hash": generate_password_hash("Admin123!"),
            "role": "admin",
        }

        auth_service = AuthService(user_repository=user_repo)
        ok_resp = auth_service.login(LoginRequestDTO(username="admin", password="Admin123!"))
        self.assertEqual(ok_resp.token_type, "Bearer")
        self.assertEqual(ok_resp.user.role, "admin")
        self.assertTrue(len(ok_resp.access_token) > 20)

        with self.assertRaises(UnauthorizedError):
            auth_service.login(LoginRequestDTO(username="admin", password="YanlisSifre"))


if __name__ == "__main__":
    unittest.main()
