"""
==============================================================================
STREAMLIT EKRAN GÖRÜNÜMLERİ PAKETİ (frontend/views/__init__.py)
==============================================================================
Bu paket, sol menüdeki her bir sekmenin UI (kullanıcı arayüzü) kodunu ayrı
modüller halinde barındırır:
- overview.py   : Tüm müşteriler listesi (sayfalamalı + opsiyonel risk filtresi)
- lookup.py     : Tekil müşteri 360° sorgulama + tahmin tarihçesi (sonraki adım)
- risky.py      : Riskli müşteriler takip listesi + CSV indir (sonraki adım)
- management.py : Müşteri ekleme / güncelleme / silme (sonraki adım)
- simulation.py : Canlı What-If churn simülasyonu (sonraki adım)
==============================================================================
"""
