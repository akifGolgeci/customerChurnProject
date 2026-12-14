"""
==============================================================================
REDIS CACHE VE CIRCUIT BREAKER BİRİM TESTLERİ (tests/test_cache.py)
==============================================================================
`src/cache/redis_client.py` içindeki Cache HIT/MISS, hata anında PostgreSQL
fallback koruması, 15 sn circuit breaker (cooldown), anahtar temizleme (invalidation),
SCAN iterasyonu ve Windows TCP hang önleyici hard_timeout davranışlarını test eder.
==============================================================================
"""

import json
import threading
import time
import unittest
from unittest.mock import MagicMock

import redis

from src.cache.redis_client import RedisCacheClient


class TestRedisCacheClient(unittest.TestCase):
    """Mock Redis istemcisiyle RedisCacheClient davranış testleri."""

    def _make_cache(self, cooldown_seconds: float = 15.0) -> RedisCacheClient:
        cache = RedisCacheClient(cooldown_seconds=cooldown_seconds)
        cache.client = MagicMock()
        return cache

    def test_get_json_cache_hit_and_miss(self):
        cache = self._make_cache()
        payload = {"customer_id": 1, "first_name": "Ahmet"}
        cache.client.get.return_value = json.dumps(payload)

        hit = cache.get_json("customer:id:1")
        self.assertEqual(hit, payload)

        cache.client.get.return_value = None
        miss = cache.get_json("customer:id:999")
        self.assertIsNone(miss)

        # Bozuk JSON cooldown tetiklemeden güvenli şekilde DB fallback (None) dönmeli
        cache.client.get.return_value = "{bozuk json"
        corrupt = cache.get_json("customer:id:999")
        self.assertIsNone(corrupt)
        self.assertFalse(cache._in_cooldown())

    def test_get_json_redis_error_triggers_cooldown_and_fallback(self):
        cache = self._make_cache()
        cache.client.get.side_effect = redis.ConnectionError("Connection refused")

        # İlk hata None döner ve cooldown başlatır
        first = cache.get_json("customer:id:1")
        self.assertIsNone(first)
        self.assertTrue(cache._in_cooldown())
        self.assertEqual(cache.client.get.call_count, 1)

        # Cooldown aktifken Redis'e hiç gitmeden anında None döner
        second = cache.get_json("customer:id:2")
        self.assertIsNone(second)
        self.assertEqual(cache.client.get.call_count, 1)

    def test_set_json_uses_ttl_and_handles_redis_error_gracefully(self):
        cache = self._make_cache()
        cache.set_json("customer:id:5", {"ok": True}, ttl_seconds=120)

        cache.client.set.assert_called_once()
        _, kwargs = cache.client.set.call_args
        self.assertEqual(kwargs["name"], "customer:id:5")
        self.assertEqual(kwargs["ex"], 120)

        cache.client.set.side_effect = redis.TimeoutError("Timed out")
        cache.set_json("customer:id:6", {"ok": True})
        self.assertTrue(cache._in_cooldown())

    def test_invalidate_customer_deletes_id_and_tc_keys(self):
        cache = self._make_cache()
        cache.invalidate_customer(customer_id=7, tc_no="48291038472")

        cache.client.delete.assert_called_once_with(
            "customer:id:7",
            "customer:tc:48291038472",
        )

    def test_invalidate_all_customers_uses_scan_iter_and_handles_error(self):
        cache = self._make_cache()
        cache.client.scan_iter.return_value = iter(
            ["customer:id:1", "customer:tc:111", "customer:id:2"]
        )
        cache.client.delete.return_value = 3

        deleted = cache.invalidate_all_customers()
        self.assertEqual(deleted, 3)
        cache.client.scan_iter.assert_called_once_with(match="customer:*", count=500)
        cache.client.delete.assert_called_once_with(
            "customer:id:1", "customer:tc:111", "customer:id:2"
        )

        cache.client.scan_iter.side_effect = redis.RedisError("Scan failed")
        self.assertEqual(cache.invalidate_all_customers(), 0)
        self.assertTrue(cache._in_cooldown())

    def test_is_healthy_success_clears_cooldown_and_error_triggers_cooldown(self):
        cache = self._make_cache()
        cache._trigger_cooldown()
        self.assertTrue(cache._in_cooldown())

        cache.client.ping.return_value = True
        self.assertTrue(cache.is_healthy(hard_timeout=0.5))
        self.assertFalse(cache._in_cooldown())

        cache.client.ping.side_effect = redis.ConnectionError("Down")
        self.assertFalse(cache.is_healthy(hard_timeout=0.5))
        self.assertTrue(cache._in_cooldown())

    def test_is_healthy_hard_timeout_stops_hanging_ping(self):
        cache = self._make_cache()
        stop_event = threading.Event()

        def slow_ping():
            stop_event.wait(2.0)
            return True

        cache.client.ping.side_effect = slow_ping
        start = time.monotonic()
        healthy = cache.is_healthy(hard_timeout=0.1)
        elapsed = time.monotonic() - start
        stop_event.set()

        self.assertFalse(healthy)
        self.assertLess(elapsed, 0.6)
        self.assertTrue(cache._in_cooldown())


if __name__ == "__main__":
    unittest.main()
