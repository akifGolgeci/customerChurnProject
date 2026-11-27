"""
==============================================================================
ORTAK ÖZELLİK MÜHENDİSLİĞİ MODÜLÜ (features.py)
==============================================================================
Train-Serving Skew (Eğitim ve Canlı Ortam Sapması) riskini sıfırlamak için,
hem train_model.py hem de Flask ChurnService bu ortak modülü kullanır.
==============================================================================
"""

import pandas as pd

# XGBoost Pipeline'ının beklediği kesin sütun listesi ve sırası
MODEL_INPUT_COLUMNS = [
    "gender",
    "city",
    "age",
    "credit_score",
    "balance",
    "tenure",
    "num_of_products",
    "is_active_member",
    "estimated_salary",
    "balance_salary_ratio",
    "age_product_risk",
    "is_low_credit",
    "is_zero_balance",
]


def apply_feature_engineering(df: pd.DataFrame) -> pd.DataFrame:
    """
    Ham müşteri verisine ileri seviye iş zekası özelliklerini ekler:
    - balance_salary_ratio : Bakiye / Maaş oranı (sıfıra bölünmeye karşı 1e-6 korumalı)
    - age_product_risk     : Yaş * Ürün sayısı (yaşlı müşteriye fazla ürün riski)
    - is_low_credit        : Kredi skoru < 400 ise 1, değilse 0
    - is_zero_balance      : Bakiyesi tamamen 0 ise 1, değilse 0
    """
    processed = df.copy()

    processed["is_active_member"] = processed["is_active_member"].astype(int)
    processed["balance_salary_ratio"] = processed["balance"] / (processed["estimated_salary"] + 1e-6)
    processed["age_product_risk"] = processed["age"] * processed["num_of_products"]
    processed["is_low_credit"] = (processed["credit_score"] < 400).astype(int)
    processed["is_zero_balance"] = (processed["balance"] == 0).astype(int)

    return processed[MODEL_INPUT_COLUMNS]
