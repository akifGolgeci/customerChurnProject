import os                                # İşletim sistemi çevre değişkenlerini (Environment Variables) okumak için
from dotenv import load_dotenv           # .env dosyasındaki gizli ayarları hafızaya yüklemek için
from sqlalchemy import create_engine     # Veritabanı bağlantı motorunu ve havuzunu (Connection Pool) kurmak için

# Proje dizinindeki .env dosyasını bulur ve içindeki anahtar=değer çiftlerini sisteme yükler.
# Eğer Docker içinde gerçek ortam değişkenleri (env) verilmişse onları bozmaz.
load_dotenv()

# PostgreSQL Veritabanı Bağlantı Ayarları
# os.getenv("ANAHTAR", "VARSAYILAN"): Değişkeni .env'den okur, bulamazsa 2. parametredeki varsayılanı kullanır.
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),          # Veritabanı sunucu adresi (Docker'da servis adı, lokalde localhost)
    "port": int(os.getenv("DB_PORT", "5432")),          # PostgreSQL portu (metin olarak geldiği için int'e çevrilir)
    "user": os.getenv("DB_USER", "postgres"),           # Yetkili veritabanı kullanıcısı
    "password": os.getenv("DB_PASSWORD", "12345"),      # Gizli veritabanı şifresi
    "database": os.getenv("DB_NAME", "churn_db")        # Kullanılacak veritabanı adı
}

# Redis Önbellek (Cache) Ayarları
REDIS_CONFIG = {
    "host": os.getenv("REDIS_HOST", "localhost"),               # Redis sunucu adresi
    "port": int(os.getenv("REDIS_PORT", "6379")),               # Redis varsayılan portu (6379)
    "ttl_seconds": int(os.getenv("CACHE_TTL_SECONDS", "300"))   # Önbellekteki verinin yaşam süresi (300 sn = 5 dk sonra silinir)
}

# Flask REST API Ayarları
API_CONFIG = {
    "host": os.getenv("API_HOST", "0.0.0.0"),           # 0.0.0.0: Docker içinde dış dünyadan/tarayıcıdan gelen istekleri kabul eder
    "port": int(os.getenv("API_PORT", "5000")),           # Flask sunucusunun dinleyeceği port
    "log_level": os.getenv("LOG_LEVEL", "INFO")         # Log detay seviyesi (INFO, WARNING, ERROR)
}

def get_connection_string():
    """SQLAlchemy'nin PostgreSQL'e bağlanabilmesi için standart URI (bağlantı cümlesi) üretir."""
    # 'postgresql+psycopg2://' diyerek sürücü olarak kurduğumuz psycopg2 kütüphanesini kullanmasını belirtiyoruz.
    return (
        f"postgresql+psycopg2://{DB_CONFIG['user']}:{DB_CONFIG['password']}@"
        f"{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
    )

def get_db_engine():
    """
    Canlı ortam (Production) standartlarında Connection Pooling (Bağlantı Havuzu) yapılandırılmış
    SQLAlchemy motorunu oluşturur. Uygulama boyunca 1 kez (Singleton) üretilip servislere dağıtılır.
    """
    return create_engine(
        get_connection_string(),
        pool_size=10,        # Aynı anda sürekli açık ve hazır bekleyen kalıcı bağlantı sayısı (her istekte yeniden bağlanma süresinden tasarruf)
        max_overflow=20,     # Çok yoğun trafikte 10 bağlantı dolarsa, geçici olarak açabilecek ekstra +20 bağlantı hakkı
        pool_pre_ping=True,  # Sorguyu göndermeden önce "PostgreSQL hala ayakta mı?" diye 1 ms kontrol yapar (kopmuş bağlantıları önler)
        pool_recycle=1800    # 1800 saniyede (30 dakika) bir eski bağlantıları kapatıp taze bağlantı açar (bellek sızıntısını önler)
    )
