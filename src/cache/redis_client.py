"""
==============================================================================
REDIS ÖNBELLEK (CACHE) YÖNETİMİ VE FALLBACK KORUMASI (cache/redis_client.py)
==============================================================================
Sık sorgulanan müşteri kayıtlarını bellek içi (In-Memory) Redis sunucusunda
saklayarak PostgreSQL yükünü azaltır ve yanıt süresini ~1 milisaniyeye düşürür.

FALLBACK (ÇÖKME KORUMASI) MİMARİSİ:
Eğer Docker üzerinde Redis konteyneri kapalıysa veya ağ koparsa, uygulama
asla 500 hatası verip çökmez! 1 saniyelik kısa timeout süresinden sonra
WARNING logu basar ve uygulamanın doğrudan PostgreSQL üzerinden çalışmaya
devam etmesini (Graceful Degradation) sağlar.
==============================================================================
"""

import json
from typing import Any, Optional
import redis
from src.config.redis_config import REDIS_CONFIG
from src.config.logger import get_logger

logger = get_logger(__name__)


class RedisCacheClient:
    """Singleton olarak yönetilen, Fallback korumalı Redis istemcisi."""

    def __init__(self):
        self.host = REDIS_CONFIG["host"]
        self.port = REDIS_CONFIG["port"]
        self.default_ttl = REDIS_CONFIG["ttl_seconds"]  # Örn: 300 saniye (5 dakika)

        # socket_connect_timeout=1: Redis kapalıysa sistem 30 saniye donmasın,
        # en fazla 1 saniye bekleyip hemen PostgreSQL fallback'ine geçsin!
        self.client = redis.Redis(
            host=self.host,
            port=self.port,
            decode_responses=True,          # Byte yerine doğrudan UTF-8 string döndürür
            socket_connect_timeout=1.0,
            socket_timeout=1.0
        )

    def is_healthy(self) -> bool:
        """Sistem sağlık kontrolü (/api/health) için Redis'e PING atar."""
        try:
            return bool(self.client.ping())
        except redis.RedisError as exc:
            logger.warning(f"Redis sağlık kontrolü başarısız (Fallback devrede): {exc}")
            return False

    def get_json(self, key: str) -> Optional[dict]:
        """
        Verilen anahtarı Redis'te arar.
        Bulursa Python dict olarak döndürür (Cache HIT).
        Bulamazsa veya Redis kapalıysa None döndürür (Cache MISS / Fallback).
        """
        try:
            raw_data = self.client.get(key)
            if raw_data is not None:
                logger.info(f"Cache HIT -> Anahtar: {key}")
                return json.loads(raw_data)
            logger.info(f"Cache MISS -> Anahtar: {key} (Veritabanına gidiliyor)")
            return None
        except redis.RedisError as exc:
            # Çökme Koruması (Fallback): Redis hatasını yutup uyarı logu basıyoruz
            logger.warning(f"Redis okuma hatası (PostgreSQL fallback aktif): {exc}")
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        """
        Veriyi JSON string'e çevirip TTL (yaşam süresi) ile Redis'e yazar.
        Süresi dolduğunda Redis veriyi otomatik siler (Bayat veri önlenir).
        """
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        try:
            serialized = json.dumps(value, default=str)
            self.client.set(name=key, value=serialized, ex=ttl)
            logger.info(f"Cache SET -> Anahtar: {key} (TTL: {ttl} sn)")
        except redis.RedisError as exc:
            logger.warning(f"Redis yazma hatası (Sistem DB ile devam ediyor): {exc}")

    def delete_keys(self, *keys: str) -> None:
        """
        Cache Invalidation (Önbellek Temizleme):
        Bir müşteri güncellendiğinde (PUT) veya silindiğinde (DELETE), eski verinin
        önbellekten dönmesini engellemek için ilgili anahtarları anında siler.
        """
        if not keys:
            return
        try:
            self.client.delete(*keys)
            logger.info(f"Cache INVALIDATED -> Silinen anahtarlar: {keys}")
        except redis.RedisError as exc:
            logger.warning(f"Redis anahtar silme hatası: {exc}")

    def invalidate_customer(self, customer_id: int, tc_no: str) -> None:
        """Hem customer_id hem de tc_no üzerinden önbelleğe alınmış anahtarları temizler."""
        self.delete_keys(
            f"customer:id:{customer_id}",
            f"customer:tc:{tc_no}"
        )
