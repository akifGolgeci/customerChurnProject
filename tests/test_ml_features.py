"""
==============================================================================
ML ÖZELLİK MÜHENDİSLİĞİ VE CHURN SERVİSİ TESTLERİ (tests/test_ml_features.py)
==============================================================================
1. `src/ml/features.py`: Eğitim ve canlı tahmin arasında tutarlılık sağlayan
   özellik mühendisliği sütun sırasını, 0 maaş korumasını ve yan etki bırakmama
   davranışını doğrular.
2. `src/services/churn_service.py`: Risk segmenti eşik sınırlarını, eksik model
   hatasını, toplu vektörel skorlamayı (`predict_batch`) ve dinamik özellik
   ağırlıklarını test eder.
==============================================================================
"""

import math
from pathlib import Path
import unittest
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from src.dtos.prediction_dto import PredictSimulationRequestDTO
from src.exceptions.exceptions import ModelNotLoadedError
from src.ml.features import MODEL_INPUT_COLUMNS, MODEL_VERSION, apply_feature_engineering
from src.services.churn_service import ChurnService


class TestFeatureEngineering(unittest.TestCase):
    """Ortak features.py boru hattının matematiksel ve yapısal doğruluğu."""

    def test_apply_feature_engineering_column_order_and_derived_values(self):
        raw_df = pd.DataFrame(
            [
                {
                    "customer_id": 101,
                    "tc_no": "48291038472",
                    "has_credit_card": True,
                    "gender": "Male",
                    "city": "İstanbul",
                    "age": 40,
                    "credit_score": 399,
                    "balance": 0.0,
                    "tenure": 3,
                    "num_of_products": 3,
                    "is_active_member": False,
                    "estimated_salary": 50000.0,
                },
                {
                    "customer_id": 102,
                    "tc_no": "58291038473",
                    "has_credit_card": False,
                    "gender": "Female",
                    "city": "Ankara",
                    "age": 30,
                    "credit_score": 400,
                    "balance": 100000.0,
                    "tenure": 5,
                    "num_of_products": 2,
                    "is_active_member": True,
                    "estimated_salary": 50000.0,
                },
            ]
        )

        result = apply_feature_engineering(raw_df)

        # Modelin beklediği 13 sütun tam sırasıyla dönmeli; ekstra alanlar elenmeli
        self.assertEqual(list(result.columns), MODEL_INPUT_COLUMNS)
        self.assertEqual(len(result.columns), 13)
        self.assertNotIn("customer_id", result.columns)
        self.assertNotIn("tc_no", result.columns)

        # İlk satır: credit_score=399 -> is_low_credit=1, balance=0 -> is_zero_balance=1
        self.assertEqual(int(result.loc[0, "is_active_member"]), 0)
        self.assertEqual(int(result.loc[0, "is_low_credit"]), 1)
        self.assertEqual(int(result.loc[0, "is_zero_balance"]), 1)
        self.assertEqual(int(result.loc[0, "age_product_risk"]), 120)
        self.assertAlmostEqual(float(result.loc[0, "balance_salary_ratio"]), 0.0)

        # İkinci satır: credit_score=400 -> is_low_credit=0, balance=100k / salary=50k -> ~2.0
        self.assertEqual(int(result.loc[1, "is_active_member"]), 1)
        self.assertEqual(int(result.loc[1, "is_low_credit"]), 0)
        self.assertEqual(int(result.loc[1, "is_zero_balance"]), 0)
        self.assertEqual(int(result.loc[1, "age_product_risk"]), 60)
        self.assertAlmostEqual(float(result.loc[1, "balance_salary_ratio"]), 2.0, places=4)

    def test_apply_feature_engineering_zero_salary_no_division_error(self):
        raw_df = pd.DataFrame(
            [
                {
                    "gender": "Female",
                    "city": "İzmir",
                    "age": 35,
                    "credit_score": 650,
                    "balance": 25000.0,
                    "tenure": 2,
                    "num_of_products": 1,
                    "is_active_member": True,
                    "estimated_salary": 0.0,
                }
            ]
        )
        result = apply_feature_engineering(raw_df)
        ratio = float(result.loc[0, "balance_salary_ratio"])
        self.assertTrue(math.isfinite(ratio))
        self.assertGreater(ratio, 0.0)

    def test_apply_feature_engineering_does_not_mutate_input_dataframe(self):
        raw_df = pd.DataFrame(
            [
                {
                    "customer_id": 1,
                    "gender": "Male",
                    "city": "İstanbul",
                    "age": 28,
                    "credit_score": 700,
                    "balance": 1000.0,
                    "tenure": 4,
                    "num_of_products": 2,
                    "is_active_member": True,
                    "estimated_salary": 40000.0,
                }
            ]
        )
        original_columns = list(raw_df.columns)
        _ = apply_feature_engineering(raw_df)

        self.assertEqual(list(raw_df.columns), original_columns)
        self.assertNotIn("balance_salary_ratio", raw_df.columns)
        self.assertEqual(raw_df["is_active_member"].dtype, bool)


class TestChurnService(unittest.TestCase):
    """ChurnService eşik sınıflandırması, hata yönetimi ve tahmin testleri."""

    def test_classify_risk_level_boundaries(self):
        service = ChurnService(models_dir=Path("nonexistent_dir_for_unit_test"))
        service.threshold = 0.65

        self.assertEqual(service.classify_risk_level(0.3499), "Düşük Risk")
        self.assertEqual(service.classify_risk_level(0.35), "Orta Risk")
        self.assertEqual(service.classify_risk_level(0.6499), "Orta Risk")
        self.assertEqual(service.classify_risk_level(0.65), "Yüksek Risk")
        self.assertEqual(service.classify_risk_level(0.92), "Yüksek Risk")

    def test_missing_model_directory_raises_model_not_loaded_error(self):
        service = ChurnService(models_dir=Path("nonexistent_dir_xyz"))
        self.assertFalse(service.is_ready())

        with self.assertRaises(ModelNotLoadedError):
            service.predict_for_customer({"gender": "Male"})

        with self.assertRaises(ModelNotLoadedError):
            service.predict_batch(pd.DataFrame([{"customer_id": 1}]))

    def test_predict_batch_empty_dataframe_returns_empty_list(self):
        service = ChurnService(models_dir=Path("nonexistent_dir_xyz"))
        service.pipeline = MagicMock()

        self.assertEqual(service.predict_batch(pd.DataFrame()), [])
        service.pipeline.predict_proba.assert_not_called()

    def test_predict_batch_scores_multiple_rows_with_threshold(self):
        service = ChurnService(models_dir=Path("nonexistent_dir_xyz"))
        service.threshold = 0.60
        mock_pipeline = MagicMock()
        mock_pipeline.predict_proba.return_value = np.array([[0.88, 0.12], [0.15, 0.85]])
        service.pipeline = mock_pipeline

        df = pd.DataFrame(
            [
                {
                    "customer_id": 10,
                    "gender": "Male",
                    "city": "İstanbul",
                    "age": 32,
                    "credit_score": 710,
                    "balance": 50000.0,
                    "tenure": 4,
                    "num_of_products": 2,
                    "is_active_member": True,
                    "estimated_salary": 75000.0,
                },
                {
                    "customer_id": 20,
                    "gender": "Female",
                    "city": "Ankara",
                    "age": 52,
                    "credit_score": 540,
                    "balance": 130000.0,
                    "tenure": 2,
                    "num_of_products": 3,
                    "is_active_member": False,
                    "estimated_salary": 90000.0,
                },
            ]
        )
        results = service.predict_batch(df)

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["customer_id"], 10)
        self.assertFalse(results[0]["predicted_churn"])
        self.assertAlmostEqual(results[0]["churn_probability"], 0.12)
        self.assertEqual(results[1]["customer_id"], 20)
        self.assertTrue(results[1]["predicted_churn"])
        self.assertAlmostEqual(results[1]["churn_probability"], 0.85)
        self.assertEqual(results[1]["model_version"], MODEL_VERSION)

    def test_churn_service_loads_dynamic_feature_importances_and_simulates(self):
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
            balance_factor = next(f for f in result.risk_factors if f.factor == "Hesap Bakiyesi")
            self.assertIn("140.000,00 TL", balance_factor.value)


if __name__ == "__main__":
    unittest.main()
