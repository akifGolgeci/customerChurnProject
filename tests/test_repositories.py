"""
==============================================================================
VERİTABANI ERİŞİM KATMANI BİRİM TESTLERİ (tests/test_repositories.py)
==============================================================================
Mock SQLAlchemy `Engine` / `Connection` kullanarak `CustomerRepository` ve
`UserRepository` sınıflarının SQL parametre bağlama, ACID transaction akışı,
allowlist sütun koruması, duplicate T.C. (`IntegrityError` -> `DuplicateTcNoError`)
ve genel SQL hata dönüşümlerini (`DatabaseOperationError`) test eder.
==============================================================================
"""

import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from src.exceptions.exceptions import DatabaseOperationError, DuplicateTcNoError
from src.repositories.customer_repository import CustomerRepository
from src.repositories.refresh_token_repository import RefreshTokenRepository
from src.repositories.user_repository import UserRepository


def _make_mock_engine():
    """`with engine.connect()` ve `with engine.begin()` bağlamlarını taklit eder."""
    engine = MagicMock()
    conn = MagicMock()
    engine.connect.return_value.__enter__.return_value = conn
    engine.begin.return_value.__enter__.return_value = conn
    return engine, conn


class TestCustomerRepository(unittest.TestCase):
    """CustomerRepository SQL/Transaction davranış testleri (Mock Engine ile)."""

    def test_check_health_true_and_false_on_sqlalchemy_error(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        self.assertTrue(repo.check_health())
        conn.execute.assert_called_once()

        conn.execute.side_effect = SQLAlchemyError("Connection lost")
        self.assertFalse(repo.check_health())

    def test_get_customer_by_tc_and_id_found_missing_and_db_error(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        conn.execute.return_value.mappings.return_value.first.return_value = {
            "customer_id": 42,
            "tc_no": "48291038472",
        }
        row = repo.get_customer_by_tc("48291038472")
        self.assertEqual(row["customer_id"], 42)

        conn.execute.return_value.mappings.return_value.first.return_value = None
        self.assertIsNone(repo.get_customer_by_id(999))

        conn.execute.side_effect = SQLAlchemyError("Query failed")
        with self.assertRaises(DatabaseOperationError):
            repo.get_customer_by_id(1)

    def test_get_all_customers_paginated_fast_path_and_combined_risk_filters(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        # 1. Filtresiz hızlı yol
        count_res = MagicMock()
        count_res.scalar.return_value = 100
        rows_res = MagicMock()
        rows_res.mappings.return_value.all.return_value = [{"customer_id": 1}]
        conn.execute.side_effect = [count_res, rows_res]

        rows, total = repo.get_all_customers_paginated(page=2, limit=25)
        self.assertEqual(total, 100)
        self.assertEqual(rows, [{"customer_id": 1}])
        data_params = conn.execute.call_args_list[1][0][1]
        self.assertEqual(data_params, {"limit": 25, "offset": 25})

        # 2. high + min_risk + max_risk kombinasyonu
        conn.execute.side_effect = [count_res, rows_res]
        repo.get_all_customers_paginated(
            page=1,
            limit=50,
            min_risk=0.70,
            max_risk=0.95,
            risk_level="high",
            risk_threshold=0.6248,
        )
        filtered_sql = str(conn.execute.call_args_list[3][0][0])
        filtered_params = conn.execute.call_args_list[3][0][1]
        self.assertIn("p.churn_probability >= :risk_threshold", filtered_sql)
        self.assertIn("p.churn_probability >= :min_risk", filtered_sql)
        self.assertIn("p.churn_probability <= :max_risk", filtered_sql)
        self.assertEqual(filtered_params["risk_threshold"], 0.6248)
        self.assertEqual(filtered_params["min_risk"], 0.70)
        self.assertEqual(filtered_params["max_risk"], 0.95)

        # 3. medium ve low risk_level dalları
        for level, expected_snippet in [
            ("medium", "p.churn_probability >= 0.35 AND p.churn_probability < :risk_threshold"),
            ("low", "p.churn_probability < 0.35"),
        ]:
            conn.execute.side_effect = [count_res, rows_res]
            repo.get_all_customers_paginated(
                page=1, limit=10, risk_level=level, risk_threshold=0.62
            )
            sql_text = str(conn.execute.call_args_list[-1][0][0])
            self.assertIn(expected_snippet, sql_text)

    def test_create_customer_with_prediction_success_duplicate_tc_and_db_error(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        insert_customer_result = MagicMock()
        insert_customer_result.scalar_one.return_value = 505
        conn.execute.side_effect = [insert_customer_result, MagicMock(), MagicMock()]

        new_id = repo.create_customer_with_prediction(
            {"tc_no": "48291038472", "first_name": "Ali"},
            {"balance": 1000.0},
            {"predicted_churn": False, "churn_probability": 0.1},
        )
        self.assertEqual(new_id, 505)
        self.assertEqual(conn.execute.call_count, 3)

        conn.execute.side_effect = IntegrityError("INSERT", {}, Exception("duplicate key"))
        with self.assertRaises(DuplicateTcNoError):
            repo.create_customer_with_prediction({}, {}, {})

        conn.execute.side_effect = SQLAlchemyError("Deadlock")
        with self.assertRaises(DatabaseOperationError):
            repo.create_customer_with_prediction({}, {}, {})

    def test_update_customer_ignores_disallowed_columns_and_inserts_prediction(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        repo.update_customer_and_insert_prediction(
            customer_id=12,
            city_update="Ankara",
            account_updates={"balance": 500.0, "is_admin; DROP TABLE users": True},
            prediction_data={"predicted_churn": False, "churn_probability": 0.2, "model_version": "v4"},
        )

        executed_sqls = [str(call[0][0]) for call in conn.execute.call_args_list]
        self.assertEqual(len(executed_sqls), 3)
        self.assertIn("UPDATE customers SET city = :city", executed_sqls[0])
        self.assertIn("UPDATE customer_accounts SET balance = :balance", executed_sqls[1])
        self.assertNotIn("DROP TABLE", executed_sqls[1])
        self.assertIn("INSERT INTO churn_predictions", executed_sqls[2])

    def test_delete_customer_found_and_not_found(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        conn.execute.return_value.mappings.return_value.first.return_value = {
            "customer_id": 9,
            "tc_no": "48291038472",
        }
        deleted = repo.delete_customer(9)
        self.assertEqual(deleted, {"customer_id": 9, "tc_no": "48291038472"})

        conn.execute.return_value.mappings.return_value.first.return_value = None
        self.assertIsNone(repo.delete_customer(999))

    def test_bulk_insert_predictions_empty_and_non_empty(self):
        engine, conn = _make_mock_engine()
        repo = CustomerRepository(engine)

        self.assertEqual(repo.bulk_insert_predictions([]), 0)
        engine.begin.assert_not_called()

        preds = [
            {"customer_id": 1, "predicted_churn": False, "churn_probability": 0.1, "model_version": "v4"},
            {"customer_id": 2, "predicted_churn": True, "churn_probability": 0.9, "model_version": "v4"},
        ]
        self.assertEqual(repo.bulk_insert_predictions(preds), 2)
        conn.execute.assert_called_once()


class TestUserRepository(unittest.TestCase):
    """UserRepository kullanıcı sorgu ve hata testleri."""

    def test_get_by_username_found_missing_and_db_error(self):
        engine, conn = _make_mock_engine()
        repo = UserRepository(engine)

        conn.execute.return_value.mappings.return_value.first.return_value = {
            "user_id": 1,
            "username": "admin",
            "password_hash": "pbkdf2:...",
            "role": "admin",
        }
        user = repo.get_by_username("admin")
        self.assertEqual(user["role"], "admin")

        conn.execute.return_value.mappings.return_value.first.return_value = None
        self.assertIsNone(repo.get_by_username("yok"))

        conn.execute.side_effect = SQLAlchemyError("DB down")
        with self.assertRaises(DatabaseOperationError):
            repo.get_by_username("admin")

    def test_get_by_id_found_missing_and_db_error(self):
        engine, conn = _make_mock_engine()
        repo = UserRepository(engine)

        conn.execute.return_value.mappings.return_value.first.return_value = {
            "user_id": 2,
            "username": "analyst",
            "password_hash": "pbkdf2:...",
            "role": "analyst",
        }
        user = repo.get_by_id(2)
        self.assertEqual(user["username"], "analyst")

        conn.execute.return_value.mappings.return_value.first.return_value = None
        self.assertIsNone(repo.get_by_id(999))

        conn.execute.side_effect = SQLAlchemyError("DB down")
        with self.assertRaises(DatabaseOperationError):
            repo.get_by_id(2)


class TestRefreshTokenRepository(unittest.TestCase):
    """RefreshTokenRepository ACID rotasyon, iptal ve hata testleri."""

    def test_create_and_get_by_hash(self):
        engine, conn = _make_mock_engine()
        repo = RefreshTokenRepository(engine)
        exp = datetime.now(timezone.utc)

        insert_res = MagicMock()
        insert_res.scalar_one.return_value = 77
        conn.execute.return_value = insert_res
        self.assertEqual(repo.create_token(1, "a" * 64, exp), 77)

        conn.execute.return_value.mappings.return_value.first.return_value = {
            "token_id": 77,
            "user_id": 1,
            "token_hash": "a" * 64,
            "revoked": False,
        }
        found = repo.get_by_hash("a" * 64)
        self.assertEqual(found["token_id"], 77)

        conn.execute.return_value.mappings.return_value.first.return_value = None
        self.assertIsNone(repo.get_by_hash("b" * 64))

    def test_rotate_token_success_and_already_revoked_returns_none(self):
        engine, conn = _make_mock_engine()
        repo = RefreshTokenRepository(engine)
        exp = datetime.now(timezone.utc)

        # Başarılı atomik rotasyon
        revoke_res = MagicMock()
        revoke_res.first.return_value = (10,)
        insert_res = MagicMock()
        insert_res.scalar_one.return_value = 11
        conn.execute.side_effect = [revoke_res, insert_res]
        self.assertEqual(repo.rotate_token(10, 1, "c" * 64, exp), 11)
        self.assertEqual(conn.execute.call_count, 2)

        # Zaten iptal edilmiş token -> None döner ve yeni token eklemez
        already_revoked_res = MagicMock()
        already_revoked_res.first.return_value = None
        conn.execute.side_effect = [already_revoked_res]
        self.assertIsNone(repo.rotate_token(10, 1, "d" * 64, exp))
        self.assertEqual(conn.execute.call_count, 3)

    def test_revoke_and_purge_methods_and_sqlalchemy_error(self):
        engine, conn = _make_mock_engine()
        repo = RefreshTokenRepository(engine)

        res_true = MagicMock()
        res_true.rowcount = 1
        res_many = MagicMock()
        res_many.rowcount = 3
        res_zero = MagicMock()
        res_zero.rowcount = 0
        conn.execute.side_effect = [res_true, res_zero, res_many, res_many]

        self.assertTrue(repo.revoke_by_hash("a" * 64))
        self.assertFalse(repo.revoke_by_hash("b" * 64))
        self.assertEqual(repo.revoke_all_for_user(1), 3)
        self.assertEqual(repo.purge_expired_tokens(), 3)

        conn.execute.side_effect = SQLAlchemyError("DB error")
        with self.assertRaises(DatabaseOperationError):
            repo.revoke_by_hash("a" * 64)


if __name__ == "__main__":
    unittest.main()
