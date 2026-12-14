"""
==============================================================================
SERVİS KATMANI BİRİM TESTLERİ (tests/test_services.py)
==============================================================================
`CustomerService` ve `AuthService` sınıflarını mock Repository, mock Cache ve
mock ChurnService ile izole ederek tüm iş kurallarını test eder:
- Cache HIT/MISS & PostgreSQL fallback
- Müşteri ekleme (POST), güncelleme (PUT), silme (DELETE) ve Cache Invalidation
- 404 Not Found, 409 Conflict (Duplicate T.C.), 400 Business Validation hataları
- Risk seviyesi & risk aralığı parametrelerinin repository'ye aktarımı
- Tekil ve toplu yeniden skorlama (boş DB kenar durumu dahil)
- Login şifre doğrulama ve user-enumeration önleme
==============================================================================
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from werkzeug.security import generate_password_hash

from src.dtos.auth_dto import LoginRequestDTO, RefreshTokenRequestDTO
from src.dtos.customer_dto import CustomerCreateRequestDTO, CustomerUpdateRequestDTO
from src.exceptions.exceptions import (
    BusinessValidationError,
    CustomerNotFoundError,
    DuplicateTcNoError,
    UnauthorizedError,
)
from src.security.jwt_utils import hash_refresh_token
from src.services.auth_service import AuthService
from src.services.customer_service import CustomerService


class TestCustomerService(unittest.TestCase):
    """CustomerService orkestrasyon ve iş mantığı testleri."""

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

    def test_lookup_requires_identifier_and_raises_404_when_missing(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        service = CustomerService(repo, cache, churn)

        with self.assertRaises(BusinessValidationError):
            service.lookup_customer()

        cache.get_json.return_value = None
        repo.get_customer_by_id.return_value = None
        with self.assertRaises(CustomerNotFoundError):
            service.lookup_customer(customer_id=99999)

    def test_lookup_cache_hit_skips_repository(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.classify_risk_level.return_value = "Düşük Risk"
        cache.get_json.return_value = {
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

        service = CustomerService(repo, cache, churn)
        result = service.lookup_customer(tc_no="48291038472")

        self.assertEqual(result.data_source, "Redis Cache")
        repo.get_customer_by_tc.assert_not_called()

    def test_lookup_cache_miss_queries_repo_and_populates_both_keys(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.classify_risk_level.return_value = "Düşük Risk"
        cache.get_json.return_value = None
        repo.get_customer_by_tc.return_value = self._sample_row()

        service = CustomerService(repo, cache, churn)
        result = service.lookup_customer(tc_no="48291038472")

        self.assertEqual(result.data_source, "PostgreSQL")
        repo.get_customer_by_tc.assert_called_once_with("48291038472")
        self.assertEqual(cache.set_json.call_count, 2)

    def test_create_customer_predicts_saves_and_propagates_duplicate_tc(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.classify_risk_level.return_value = "Düşük Risk"
        churn.predict_for_customer.return_value = {
            "predicted_churn": False,
            "churn_probability": 0.15,
            "risk_percentage": 15.0,
            "risk_level": "Düşük Risk",
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
        }
        repo.create_customer_with_prediction.return_value = 1
        repo.get_customer_by_id.return_value = self._sample_row()

        dto = CustomerCreateRequestDTO(
            tc_no="48291038472",
            first_name="Ahmet",
            last_name="Yılmaz",
            gender="Male",
            date_of_birth="20-05-1990",
            city="İstanbul",
            estimated_salary=80000.0,
        )
        service = CustomerService(repo, cache, churn)
        res = service.create_customer(dto)

        churn.predict_for_customer.assert_called_once()
        repo.create_customer_with_prediction.assert_called_once()
        self.assertEqual(res.customer.customer_id, 1)

        repo.create_customer_with_prediction.side_effect = DuplicateTcNoError()
        with self.assertRaises(DuplicateTcNoError):
            service.create_customer(dto)

    def test_update_and_delete_nonexistent_customer_raise_404(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        repo.get_customer_by_id.return_value = None
        repo.delete_customer.return_value = None

        service = CustomerService(repo, cache, churn)
        with self.assertRaises(CustomerNotFoundError):
            service.update_customer(999, CustomerUpdateRequestDTO(balance=100.0))

        with self.assertRaises(CustomerNotFoundError):
            service.delete_customer(999)

    def test_update_customer_repredicts_and_invalidates_cache(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.classify_risk_level.return_value = "Yüksek Risk"
        churn.predict_for_customer.return_value = {
            "predicted_churn": True,
            "churn_probability": 0.82,
            "risk_percentage": 82.0,
            "risk_level": "Yüksek Risk",
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
        }
        updated_row = {
            **self._sample_row(),
            "balance": 0.0,
            "predicted_churn": True,
            "churn_probability": 0.82,
        }
        repo.get_customer_by_id.side_effect = [self._sample_row(), updated_row]

        service = CustomerService(repo, cache, churn)
        result = service.update_customer(1, CustomerUpdateRequestDTO(balance=0.0))

        churn.predict_for_customer.assert_called_once()
        repo.update_customer_and_insert_prediction.assert_called_once()
        cache.invalidate_customer.assert_called_once_with(
            customer_id=1, tc_no="48291038472"
        )
        self.assertTrue(result.customer.latest_prediction.predicted_churn)

    def test_delete_customer_invalidates_cache(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        repo.delete_customer.return_value = {"customer_id": 1, "tc_no": "48291038472"}

        service = CustomerService(repo, cache, churn)
        res = service.delete_customer(1)

        self.assertEqual(res.deleted_customer_id, 1)
        cache.invalidate_customer.assert_called_once_with(
            customer_id=1, tc_no="48291038472"
        )

    def test_get_all_customers_forwards_filters_and_rejects_inverted_range(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.threshold = 0.6248
        repo.get_all_customers_paginated.return_value = (
            [
                {
                    "customer_id": 1,
                    "tc_no": "48291038472",
                    "full_name": "Ahmet Yılmaz",
                    "gender": "Male",
                    "city": "İstanbul",
                    "age": 36,
                    "balance": 50000.0,
                    "credit_score": 700,
                    "num_of_products": 2,
                    "is_active_member": True,
                    "predicted_churn": True,
                    "churn_probability": 0.81,
                    "prediction_date": "2026-11-29 12:00:00",
                }
            ],
            1,
        )

        service = CustomerService(repo, cache, churn)
        res = service.get_all_customers(
            page=1, limit=25, min_risk=0.7, max_risk=0.9, risk_level="high"
        )
        self.assertEqual(res.total_count, 1)
        self.assertEqual(res.items[0].risk_percentage, 81.0)
        repo.get_all_customers_paginated.assert_called_once_with(
            page=1,
            limit=25,
            min_risk=0.7,
            max_risk=0.9,
            risk_level="high",
            risk_threshold=0.6248,
        )

        with self.assertRaises(BusinessValidationError):
            service.get_all_customers(min_risk=0.8, max_risk=0.2)

    def test_get_prediction_history_computes_pagination_and_checks_customer_exists(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        repo.get_customer_by_id.return_value = self._sample_row()
        repo.get_prediction_history.return_value = (
            [
                {
                    "prediction_id": 11,
                    "predicted_churn": False,
                    "churn_probability": 0.22,
                    "model_version": "v4.0",
                    "prediction_date": "2026-12-01 10:00:00",
                }
            ],
            25,
        )

        service = CustomerService(repo, cache, churn)
        res = service.get_prediction_history(customer_id=1, page=2, limit=10)
        self.assertEqual(res.total_records, 25)
        self.assertEqual(res.total_pages, 3)
        self.assertEqual(len(res.history), 1)

        repo.get_customer_by_id.return_value = None
        with self.assertRaises(CustomerNotFoundError):
            service.get_prediction_history(customer_id=999, page=1, limit=10)

    def test_rescore_customer_inserts_prediction_and_invalidates_cache(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        churn.classify_risk_level.return_value = "Yüksek Risk"
        churn.predict_for_customer.return_value = {
            "predicted_churn": True,
            "churn_probability": 0.78,
            "risk_percentage": 78.0,
            "risk_level": "Yüksek Risk",
            "model_version": "XGBoost_Advanced_F1_Maximized_v4.0",
        }
        updated_row = {
            **self._sample_row(),
            "predicted_churn": True,
            "churn_probability": 0.78,
        }
        repo.get_customer_by_id.side_effect = [self._sample_row(), updated_row]

        service = CustomerService(repo, cache, churn)
        result = service.rescore_customer(1)

        churn.predict_for_customer.assert_called_once()
        repo.insert_prediction.assert_called_once()
        cache.invalidate_customer.assert_called_once_with(
            customer_id=1, tc_no="48291038472"
        )
        self.assertEqual(result.customer.latest_prediction.churn_probability, 0.78)

    def test_rescore_all_customers_empty_db_skips_ml_and_bulk_insert(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
        repo.get_all_customers_for_scoring.return_value = []

        service = CustomerService(repo, cache, churn)
        result = service.rescore_all_customers()

        self.assertEqual(result.total_scored, 0)
        self.assertEqual(result.risky_count, 0)
        churn.predict_batch.assert_not_called()
        repo.bulk_insert_predictions.assert_not_called()

    def test_rescore_all_customers_batch_inserts_and_invalidates_all_cache(self):
        repo, cache, churn = MagicMock(), MagicMock(), MagicMock()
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


class TestAuthService(unittest.TestCase):
    """AuthService giriş, Refresh Token Rotation, Reuse Detection ve Logout testleri."""

    def test_login_stores_sha256_hash_and_anti_enumeration(self):
        user_repo = MagicMock()
        user_repo.get_by_username.return_value = {
            "user_id": 1,
            "username": "admin",
            "password_hash": generate_password_hash("Admin123!"),
            "role": "admin",
        }
        refresh_repo = MagicMock()
        refresh_repo.create_token.return_value = 10

        auth_service = AuthService(
            user_repository=user_repo,
            refresh_token_repository=refresh_repo,
        )
        ok_resp = auth_service.login(
            LoginRequestDTO(username="admin", password="Admin123!")
        )
        self.assertEqual(ok_resp.token_type, "Bearer")
        self.assertEqual(ok_resp.expires_in_minutes, 15)
        self.assertEqual(ok_resp.refresh_expires_in_minutes, 1440)
        self.assertEqual(ok_resp.user.role, "admin")
        self.assertTrue(len(ok_resp.access_token) > 20)
        self.assertTrue(len(ok_resp.refresh_token) >= 40)

        refresh_repo.create_token.assert_called_once()
        stored_kwargs = refresh_repo.create_token.call_args.kwargs
        self.assertEqual(
            stored_kwargs["token_hash"], hash_refresh_token(ok_resp.refresh_token)
        )
        self.assertNotEqual(stored_kwargs["token_hash"], ok_resp.refresh_token)

        with self.assertRaises(UnauthorizedError) as wrong_pw_ctx:
            auth_service.login(LoginRequestDTO(username="admin", password="YanlisSifre"))

        user_repo.get_by_username.return_value = None
        with self.assertRaises(UnauthorizedError) as unknown_ctx:
            auth_service.login(LoginRequestDTO(username="olmayan", password="Admin123!"))

        self.assertEqual(wrong_pw_ctx.exception.message, unknown_ctx.exception.message)

    def test_refresh_happy_path_rotates_token_and_loads_fresh_user(self):
        raw_refresh = "sample_valid_refresh_token_1234567890"
        user_repo = MagicMock()
        user_repo.get_by_id.return_value = {
            "user_id": 2,
            "username": "analyst",
            "password_hash": "pbkdf2:...",
            "role": "analyst",
        }
        refresh_repo = MagicMock()
        refresh_repo.get_by_hash.return_value = {
            "token_id": 50,
            "user_id": 2,
            "token_hash": hash_refresh_token(raw_refresh),
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
            "revoked": False,
        }
        refresh_repo.rotate_token.return_value = 51

        auth_service = AuthService(user_repo, refresh_repo)
        res = auth_service.refresh(RefreshTokenRequestDTO(refresh_token=raw_refresh))

        self.assertEqual(res.user.username, "analyst")
        self.assertEqual(res.expires_in_minutes, 15)
        self.assertEqual(res.refresh_expires_in_minutes, 1440)
        self.assertNotEqual(res.refresh_token, raw_refresh)
        user_repo.get_by_id.assert_called_once_with(2)
        refresh_repo.rotate_token.assert_called_once()
        rotate_kwargs = refresh_repo.rotate_token.call_args.kwargs
        self.assertEqual(rotate_kwargs["old_token_id"], 50)
        self.assertEqual(
            rotate_kwargs["new_token_hash"], hash_refresh_token(res.refresh_token)
        )

    def test_refresh_rejects_unknown_reused_expired_and_race_conflict(self):
        raw_refresh = "sample_valid_refresh_token_1234567890"
        req = RefreshTokenRequestDTO(refresh_token=raw_refresh)

        # 1. Bilinmeyen token -> 401
        user_repo, refresh_repo = MagicMock(), MagicMock()
        refresh_repo.get_by_hash.return_value = None
        auth_service = AuthService(user_repo, refresh_repo)
        with self.assertRaises(UnauthorizedError):
            auth_service.refresh(req)

        # 2. Daha önce iptal edilmiş token (Reuse Detection) -> revoke_all_for_user + 401
        refresh_repo.reset_mock()
        refresh_repo.get_by_hash.return_value = {
            "token_id": 50,
            "user_id": 2,
            "token_hash": hash_refresh_token(raw_refresh),
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
            "revoked": True,
        }
        with self.assertRaises(UnauthorizedError):
            auth_service.refresh(req)
        refresh_repo.revoke_all_for_user.assert_called_once_with(2)

        # 3. Süresi dolmuş token -> revoke_by_hash + 401
        refresh_repo.reset_mock()
        refresh_repo.get_by_hash.return_value = {
            "token_id": 50,
            "user_id": 2,
            "token_hash": hash_refresh_token(raw_refresh),
            "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1),
            "revoked": False,
        }
        with self.assertRaises(UnauthorizedError):
            auth_service.refresh(req)
        refresh_repo.revoke_by_hash.assert_called_once_with(hash_refresh_token(raw_refresh))

        # 4. Eşzamanlı rotasyon çakışması (rotate_token -> None) -> revoke_all_for_user + 401
        refresh_repo.reset_mock()
        user_repo.get_by_id.return_value = {"user_id": 2, "username": "analyst", "role": "analyst"}
        refresh_repo.get_by_hash.return_value = {
            "token_id": 50,
            "user_id": 2,
            "token_hash": hash_refresh_token(raw_refresh),
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
            "revoked": False,
        }
        refresh_repo.rotate_token.return_value = None
        with self.assertRaises(UnauthorizedError):
            auth_service.refresh(req)
        refresh_repo.revoke_all_for_user.assert_called_once_with(2)

    def test_logout_revokes_token_hash_and_returns_dto(self):
        raw_refresh = "sample_valid_refresh_token_1234567890"
        user_repo, refresh_repo = MagicMock(), MagicMock()
        refresh_repo.revoke_by_hash.return_value = True

        auth_service = AuthService(user_repo, refresh_repo)
        res = auth_service.logout(RefreshTokenRequestDTO(refresh_token=raw_refresh))

        refresh_repo.revoke_by_hash.assert_called_once_with(hash_refresh_token(raw_refresh))
        self.assertTrue(res.revoked)
        self.assertIn("sonlandırıldı", res.message)


if __name__ == "__main__":
    unittest.main()
