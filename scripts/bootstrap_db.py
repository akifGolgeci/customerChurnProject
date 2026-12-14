"""
==============================================================================
DOCKER OTOMATİK İLK KURULUM BETİĞİ (scripts/bootstrap_db.py)
==============================================================================
`docker compose up --build` ile sistem sıfırdan ayağa kalktığında, kullanıcının
manuel hiçbir kurulum scripti çalıştırmasına gerek kalmadan veritabanını hazırlar:

1. PostgreSQL bağlantısı tamamen hazır olana kadar bekler (retry).
2. `customers`, `customer_accounts`, `churn_predictions`, `users` ve `refresh_tokens`
   tablolarını idempotent olarak (yoksa) oluşturur.
3. `customers` tablosu boşsa Kaggle verisini indirip 10.000 zenginleştirilmiş
   müşteriyi ekler; doluysa hiçbir şeye dokunmaz.
4. `churn_predictions` tablosu boşsa ve eğitilmiş XGBoost modeli hazırsa
   10.000 müşteriyi ~1 saniyede toplu skorlayıp tahmin tablosunu doldurur.
==============================================================================
"""

from pathlib import Path
import sys
import time

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

# Proje kök dizinini import yoluna ekle (docker konteynerinde /app)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.init_database import (
    create_database_schema,
    insert_normalized_data,
    load_and_enrich_data,
    seed_default_users,
)
from src.cache.redis_client import RedisCacheClient
from src.config.db_config import get_db_engine
from src.config.logger import get_logger
from src.repositories.customer_repository import CustomerRepository
from src.repositories.refresh_token_repository import RefreshTokenRepository
from src.services.churn_service import ChurnService
from src.services.customer_service import CustomerService

logger = get_logger(__name__)


def wait_for_postgres(engine, max_retries: int = 20, delay: float = 1.5) -> None:
    """PostgreSQL bağlantısı sorgu kabul edene kadar kısa aralıklarla bekler."""
    for attempt in range(1, max_retries + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1;"))
            logger.info("PostgreSQL veritabanı bağlantısı doğrulandı.")
            return
        except SQLAlchemyError as exc:
            logger.warning(
                f"PostgreSQL henüz hazır değil ({attempt}/{max_retries}): {exc}"
            )
            time.sleep(delay)
    raise RuntimeError("PostgreSQL veritabanına maksimum deneme sonunda ulaşılamadı.")


def bootstrap_database() -> None:
    """3NF şemayı, 10.000 müşteri verisini ve başlangıç churn tahminlerini idempotent kurar."""
    engine = get_db_engine()
    wait_for_postgres(engine)

    # 1. Şema ve indeksleri yoksa oluştur + varsayılan kullanıcıları kontrol et
    create_database_schema(engine)
    seed_default_users(engine)

    # Süresi dolmuş eski refresh token kayıtlarını başlangıçta temizle
    purged_tokens = RefreshTokenRepository(engine=engine).purge_expired_tokens()
    if purged_tokens > 0:
        logger.info(f"Süresi dolmuş {purged_tokens} adet refresh token kaydı temizlendi.")

    # 2. Müşteri tablosunu kontrol et; boşsa 10.000 kaydı yükle
    with engine.connect() as conn:
        customer_count = conn.execute(text("SELECT COUNT(*) FROM customers;")).scalar() or 0

    if customer_count == 0:
        logger.info("Müşteri tablosu boş — ilk kurulum verisi indiriliyor ve yükleniyor...")
        enriched_df = load_and_enrich_data()
        insert_normalized_data(enriched_df, engine)
    else:
        logger.info(f"Veritabanında zaten {customer_count} müşteri mevcut; seed adımı atlandı.")

    # 3. Tahmin tablosunu kontrol et; boşsa hazır XGBoost modeliyle toplu skorla
    with engine.connect() as conn:
        prediction_count = conn.execute(text("SELECT COUNT(*) FROM churn_predictions;")).scalar() or 0

    if prediction_count == 0:
        churn_service = ChurnService()
        if churn_service.is_ready():
            logger.info("Tahmin tablosu boş — hazır XGBoost modeli ile toplu skorlama yapılıyor...")
            repository = CustomerRepository(engine=engine)
            cache = RedisCacheClient()
            customer_service = CustomerService(
                repository=repository,
                cache=cache,
                churn_service=churn_service,
            )
            batch_result = customer_service.rescore_all_customers()
            logger.info(
                f"Başlangıç tahminleri tamamlandı: {batch_result.total_scored} müşteri "
                f"({batch_result.risky_count} riskli) — {batch_result.duration_seconds} sn."
            )
        else:
            logger.warning("XGBoost model dosyası bulunamadığı için başlangıç skorlaması atlandı.")
    else:
        logger.info(f"Tahmin tablosunda zaten {prediction_count} kayıt mevcut; atlandı.")


if __name__ == "__main__":
    bootstrap_database()
