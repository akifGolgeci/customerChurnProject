"""
==============================================================================
STREAMLIT FRONTEND PAKETİ (frontend/__init__.py)
==============================================================================
Bu paket, Banka Müşteri Kaybı (Churn) Tahmin ve Yönetim Sistemi'nin
kullanıcı arayüzünü (Streamlit) ve Flask REST API ile konuşan HTTP istemcisini
barındırır.

Mimari Kural: Frontend katmanı asla doğrudan PostgreSQL, Redis veya src/
altındaki backend modüllerine erişmez; tüm işlemler HTTP üzerinden REST API ile
yapılır.
==============================================================================
"""
