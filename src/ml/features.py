"""
==============================================================================
ORTAK ÖZELLİK MÜHENDİSLİĞİ MODÜLÜ (features.py)
==============================================================================
Neden Bu Dosyaya İhtiyacımız Var?
Makine öğrenmesi projelerinde 'Train-Serving Skew' (Eğitim ve Canlı Ortam Sapması)
en tehlikeli hatalardan biridir. Model eğitilirken yapılan matematiksel formüllerin
ve sütun sırasının, canlı Flask API'sinden gelen tekil tahmin isteğinde de
BİREBİR AYNI olması zorunludur. Bu dosya tek gerçek kaynak (Single Source of Truth) görevi görür.
==============================================================================
"""

import pandas as pd  # Gelen ham verileri tablo (DataFrame) formatında işlemek için

# Eğitim (train_model.py) ve canlı API (churn_service.py) tarafından ortak kullanılan model sürüm etiketi
MODEL_VERSION = "XGBoost_Advanced_F1_Maximized_v4.0"

# XGBoost Pipeline'ının eğitildiği ve canlıda tahmin yaparken beklediği KESİN sütun sırası.
# Sütunların sırası veya adı değişirse model hata verir ya da yanlış tahmin üretir.
MODEL_INPUT_COLUMNS = [
    "gender",                # Cinsiyet ('Male' / 'Female') -> Pipeline içinde OneHotEncoder'a girer
    "city",                  # Şehir ('İstanbul', 'Ankara', 'İzmir') -> Pipeline içinde OneHotEncoder'a girer
    "age",                   # Dinamik Yaş -> Pipeline içinde StandardScaler'a girer
    "credit_score",          # Kredi Skoru -> Pipeline içinde StandardScaler'a girer
    "balance",               # Hesap Bakiyesi -> Pipeline içinde StandardScaler'a girer
    "tenure",                # Bankayla Çalışma Yılı -> Pipeline içinde StandardScaler'a girer
    "num_of_products",       # Kullanılan Ürün Sayısı -> Pipeline içinde StandardScaler'a girer
    "is_active_member",      # Aktif Üye mi? (0 veya 1) -> Pipeline içinden passthrough ile doğrudan geçer
    "estimated_salary",      # Tahmini Yıllık Maaş -> Pipeline içinde StandardScaler'a girer
    "balance_salary_ratio",  # Türetilen Özellik 1: Bakiye / Maaş oranı
    "age_product_risk",      # Türetilen Özellik 2: Yaş x Ürün Sayısı çarpımı
    "is_low_credit",         # Türetilen Özellik 3: Düşük kredi skoru bayrağı (0 veya 1)
    "is_zero_balance",       # Türetilen Özellik 4: Sıfır bakiye bayrağı (0 veya 1)
]


def apply_feature_engineering(df: pd.DataFrame) -> pd.DataFrame:
    """
    Gelen ham müşteri tablosuna (ister 10.000 satır, ister API'den gelen 1 satır olsun)
    ileri seviye iş zekası özelliklerini hesaplayıp ekler ve sadece modelin beklediği
    13 sütunu kesin sırasıyla döndürür.
    """
    # Orijinal DataFrame'i bozmamak (yan etki bırakmamak) için güvenli bir kopya oluşturuyoruz
    processed = df.copy()

    # Boolean (True/False) gelebilecek aktiflik sütununu model için kesin 0 ve 1 tamsayısına çeviriyoruz
    processed["is_active_member"] = processed["is_active_member"].astype(int)

    # 1. Bakiye / Maaş Oranı: Müşterinin maaşına kıyasla bankada ne kadar birikimi olduğunu ölçer.
    # + 1e-6 (0.000001): Maaş 0 girilirse 'Sıfıra Bölme Hatası' (ZeroDivisionError / inf) çıkmasını önler.
    processed["balance_salary_ratio"] = processed["balance"] / (processed["estimated_salary"] + 1e-6)

    # 2. Yaş x Ürün Riski: Yaşlı müşterilere 3-4 adet ürün satıldığında terk riskinin artmasını yakalar.
    processed["age_product_risk"] = processed["age"] * processed["num_of_products"]

    # 3. Düşük Kredi Skoru Bayrağı: Kredi skoru 400'ün altındaysa True->1, değilse False->0 üretir.
    processed["is_low_credit"] = (processed["credit_score"] < 400).astype(int)

    # 4. Sıfır Bakiye Bayrağı: Hesabında hiç para kalmamış müşterileri (1) ayrı bir risk grubu olarak işaretler.
    processed["is_zero_balance"] = (processed["balance"] == 0).astype(int)

    # customer_id, tc_no, is_churned veya has_credit_card gibi modelde istenmeyen sütunları dışarıda bırakıp
    # sadece MODEL_INPUT_COLUMNS listesinde tanımlanan 13 sütunu tam sırasıyla döndürüyoruz.
    return processed[MODEL_INPUT_COLUMNS]
