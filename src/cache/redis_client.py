"""
==============================================================================
REDIS ÖNBELLEK (CACHE) YÖNETİMİ VE FALLBACK KORUMASI (cache/redis_client.py)
==============================================================================
Sık sorgulanan müşteri kayıtlarını bellek içi (In-Memory) Redis sunucusunda
saklayarak PostgreSQL yükünü azaltır ve yanıt süresini ~1 milisaniyeye düşürür.

FALLBACK + CIRCUIT BREAKER (ÇÖKME KORUMASI) MİMARİSİ:
Eğer Docker üzerinde Redis konteyneri kapalıysa veya ağ koparsa, uygulama
asla 500 hatası verip çökmez! 1 saniyelik kısa timeout süresinden sonra
WARNING logu basar, 15 saniyelik kısa bir bekleme (cooldown) süresince tekrar
Redis'e çarpıp sistemi yavaşlatmaz ve doğrudan PostgreSQL üzerinden çalışmaya
devam eder (Graceful Degradation).
==============================================================================
"""

import json
import threading
import time
from typing import Any, Optional
import redis
from src.config.redis_config import REDIS_CONFIG
from src.config.logger import get_logger

logger = get_logger(__name__)


class RedisCacheClient:
    """Singleton olarak yönetilen, Fallback + Cooldown korumalı Redis istemcisi."""

    def __init__(self, cooldown_seconds: float = 15.0):
        self.host = REDIS_CONFIG["host"]
        self.port = REDIS_CONFIG["port"]
        self.default_ttl = REDIS_CONFIG["ttl_seconds"]  # Örn: 300 saniye (5 dakika)
        self.cooldown_seconds = cooldown_seconds
        self._cooldown_until: float = 0.0

        # socket_connect_timeout=1: Redis kapalıysa tekrar tekrar bekleyip
        # istekleri dondurmadan hemen PostgreSQL fallback'ine geçsin.
        self.client = redis.Redis(
            host=self.host,
            port=self.port,
            decode_responses=True,          # Byte yerine doğrudan UTF-8 string döndürür
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )

    def _in_cooldown(self) -> bool:
        """Redis yakın zamanda hata verdiyse kısa süreliğine tekrar denemeyi atlar."""
        return time.monotonic() < self._cooldown_until

    def _trigger_cooldown(self) -> None:
        """Redis erişilemez olduğunda circuit breaker sayacını başlatır."""
        self._cooldown_until = time.monotonic() + self.cooldown_seconds

    def is_healthy(self, hard_timeout: float = 1.5) -> bool:
        """
        Sistem sağlık kontrolü (/api/health) için Redis'e gerçek PING atar.
        Windows TCP yığını kapalı portta ~26 sn bekleyebildiği için PING işlemini
        daemon thread içine alıp `hard_timeout` (1.5 sn) içinde kesin sonlandırır.
        Redis sonradan açıldığında cooldown'u sıfırlayarak hemen UP görünmesini sağlar.
        """
        result: dict[str, Any] = {"ok": False, "error": None}

        def _ping() -> None:
            try:
                result["ok"] = bool(self.client.ping())
            except redis.RedisError as exc:
                result["error"] = exc

        probe_thread = threading.Thread(target=_ping, daemon=True)
        probe_thread.start()
        probe_thread.join(timeout=hard_timeout)

        if probe_thread.is_alive():
            self._trigger_cooldown()
            logger.warning(
                f"Redis sağlık kontrolü zaman aşımına uğradı ({hard_timeout} sn) — Fallback devrede."
            )
            return False

        if result["ok"]:
            self._cooldown_until = 0.0
            return True

        self._trigger_cooldown()
        if result["error"] is not None:
            logger.warning(f"Redis sağlık kontrolü başarısız (Fallback devrede): {result['error']}")
        return False

    def get_json(self, key: str) -> Optional[dict]:
        """
        Verilen anahtarı Redis'te arar.
        Bulursa Python dict olarak döndürür (Cache HIT).
        Bulamazsa veya Redis kapalıysa None döndürür (Cache MISS / Fallback).
        """
        if self._in_cooldown():
            return None
        try:
            raw_data = self.client.get(key)
            if raw_data is not None:
                logger.info(f"Cache HIT -> Anahtar: {key}")
                return json.loads(raw_data)
            logger.info(f"Cache MISS -> Anahtar: {key} (Veritabanına gidiliyor)")
            return None
        except (json.JSONDecodeError, TypeError) as exc:
            # Bozuk/eski formatlı cache kaydı varsa cooldown tetiklemeden DB fallback'e düş
            logger.warning(f"Redis JSON ayrıştırma hatası (DB fallback devrede): {exc}")
            return None
        except redis.RedisError as exc:
            # Çökme Koruması (Fallback): Redis hatasını yutup uyarı logu basıyoruz
            self._trigger_cooldown()
            logger.warning(f"Redis okuma hatası (PostgreSQL fallback aktif): {exc}")
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        """
        Veriyi JSON string'e çevirip TTL (yaşam süresi) ile Redis'e yazar.
        Süresi dolduğunda Redis veriyi otomatik siler (Bayat veri önlenir).
        """
        if self._in_cooldown():
            return
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        try:
            serialized = json.dumps(value, default=str)
            self.client.set(name=key, value=serialized, ex=ttl)
            logger.info(f"Cache SET -> Anahtar: {key} (TTL: {ttl} sn)")
        except redis.RedisError as exc:
            self._trigger_cooldown()
            logger.warning(f"Redis yazma hatası (Sistem DB ile devam ediyor): {exc}")

    def delete_keys(self, *keys: str) -> None:
        """
        Cache Invalidation (Önbellek Temizleme):
        Bir müşteri güncellendiğinde (PUT) veya silindiğinde (DELETE), eski verinin
        önbellekten dönmesini engellemek için ilgili anahtarları anında siler.
        """
        if not keys or self._in_cooldown():
            return
        try:
            self.client.delete(*keys)
            logger.info(f"Cache INVALIDATED -> Silinen anahtarlar: {keys}")
        except redis.RedisError as exc:
            self._trigger_cooldown()
            logger.warning(f"Redis anahtar silme hatası: {exc}")

    def invalidate_customer(self, customer_id: int, tc_no: str) -> None:
        """Hem customer_id hem de tc_no üzerinden önbelleğe alınmış anahtarları temizler."""
        self.delete_keys(
            f"customer:id:{customer_id}",
            f"customer:tc:{tc_no}",
        )

    def invalidate_all_customers(self) -> int:
        """
        Toplu skorlama sonrasında tüm müşteri önbellek anahtarlarını (`customer:*`)
        SCAN ile bloklamadan parça parça bulup siler. Silinen anahtar sayısını döner.
        """
        if self._in_cooldown():
            return 0
        deleted_count = 0
        try:
            batch: list[str] = []
            for key in self.client.scan_iter(match="customer:*", count=500):
                batch.append(key)
                if len(batch) >= 500:
                    deleted_count += int(self.client.delete(*batch))
                    batch.clear()
            if batch:
                deleted_count += int(self.client.delete(*batch))
            logger.info(f"Toplu cache temizliği tamamlandı -> Silinen anahtar: {deleted_count}")
            return deleted_count
        except redis.RedisError as exc:
            self._trigger_cooldown()
            logger.warning(f"Toplu Redis temizleme hatası (Sistem DB ile devam ediyor): {exc}")
            return 0
