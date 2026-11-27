import os
from dotenv import load_dotenv
from sqlalchemy import create_engine

# .env dosyasındaki değişkenleri sisteme yükle
load_dotenv()

# PostgreSQL Veritabanı Bağlantı Ayarları
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", "12345"),
    "database": os.getenv("DB_NAME", "churn_db")
}

# Redis Önbellek (Cache) Ayarları
REDIS_CONFIG = {
    "host": os.getenv("REDIS_HOST", "localhost"),
    "port": int(os.getenv("REDIS_PORT", "6379")),
    "ttl_seconds": int(os.getenv("CACHE_TTL_SECONDS", "300"))
}

# Flask API Ayarları
API_CONFIG = {
    "host": os.getenv("API_HOST", "0.0.0.0"),
    "port": int(os.getenv("API_PORT", "5000")),
    "log_level": os.getenv("LOG_LEVEL", "INFO")
}

def get_connection_string():
    """SQLAlchemy için PostgreSQL bağlantı adresini üretir."""
    return (
        f"postgresql+psycopg2://{DB_CONFIG['user']}:{DB_CONFIG['password']}@"
        f"{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
    )

def get_db_engine():
    """
    Production standartlarında Connection Pooling (Bağlantı Havuzu) yapılandırılmış
    SQLAlchemy motorunu (Singleton olarak kullanılmak üzere) oluşturur.
    """
    return create_engine(
        get_connection_string(),
        pool_size=10,        # Havuzda hazır bekleyen kalıcı bağlantı sayısı
        max_overflow=20,     # Yoğun trafik anında ek olarak açılabilecek bağlantı sayısı
        pool_pre_ping=True,  # Sorgu öncesi bağlantının canlı olduğunu test eder (kopmaları önler)
        pool_recycle=1800    # 30 dakikada bir bağlantıları tazeler
    )
