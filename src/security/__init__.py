"""
==============================================================================
GÜVENLİK KATMANI PAKETİ (src/security/__init__.py)
==============================================================================
Projenin tüm HTTP ve kimlik güvenliği kurallarını tek çatıda toplar:

1. jwt_utils.py    -> Kullanıcı girişi sonrası imzalı JWT token üretir ve çözer.
2. decorators.py   -> Endpoint'lerin başına konulan @require_auth / @require_roles
                      bekçilerini barındırır (401 ve 403 kararlarını verir).
3. rate_limiter.py -> Brute-force şifre denemelerini ve aşırı istekleri engeller (429).
4. headers.py      -> Tüm HTTP yanıtlarına tarayıcı güvenlik başlıkları ekler.
==============================================================================
"""
