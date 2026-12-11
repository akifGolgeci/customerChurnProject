"""
==============================================================================
İSTEK HIZ SINIRLANDIRICI - RATE LIMITER (src/security/rate_limiter.py)
==============================================================================
Brute-force (kaba kuvvet) saldırısı nedir?
Kötü niyetli bir botun `/api/auth/login` adresine saniyede yüzlerce şifre
denemesi göndermesidir. Rate Limiter aynı IP adresinden gelen istek sayısını
sayar; sınır aşılınca isteği backend'e bile sokmadan `HTTP 429 Too Many Requests`
ile reddeder.

Redis + Fallback Mantığı:
- Redis açıksa sayaçları Redis'te tutar (Docker'da birden fazla Gunicorn worker'ı
  olduğunda tüm worker'lar aynı sayacı paylaşır!).
- Redis kapalıysa uygulama açılışta çökmesin diye bellek içi (`memory://`)
  sayaç moduna geçer.
==============================================================================
"""

from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from src.cache.redis_client import RedisCacheClient
from src.config.logger import get_logger

logger = get_logger(__name__)


def create_rate_limiter(app: Flask, cache_client: RedisCacheClient) -> Limiter:
    """Flask uygulaması için Redis destekli (Fallback korumalı) Limiter oluşturur."""
    # Uygulama açılırken Redis'e 1 saniyelik kısa bir sağlık kontrolü atıyoruz
    if cache_client.is_healthy(hard_timeout=1.0):
        storage_uri = f"redis://{cache_client.host}:{cache_client.port}"
        logger.info("Rate Limiter Redis depolaması ile başlatılıyor.")
    else:
        storage_uri = "memory://"
        logger.warning("Redis erişilemediği için Rate Limiter memory:// fallback modunda.")

    return Limiter(
        # Her kullanıcıyı IP adresine göre ayrı ayrı say
        key_func=get_remote_address,
        app=app,
        storage_uri=storage_uri,
        # Çalışma sırasında Redis aniden kapanırsa 1 sn içinde pes edip memory'ye düşsün
        storage_options={"socket_connect_timeout": 1, "socket_timeout": 1},
        in_memory_fallback_enabled=True,
        # Tüm API genelinde tek bir IP dakikada en fazla 200 istek atabilir
        # (Login için auth_controller.py içinde ayrıca "10 per minute" tanımlıdır)
        default_limits=["200 per minute"],
    )
