import os                                # İşletim sistemi çevre değişkenlerini (Environment Variables) okumak için
from dotenv import load_dotenv           # .env dosyasındaki gizli ayarları hafızaya yüklemek için
from sqlalchemy import create_engine     # Veritabanı bağlantı motorunu ve havuzunu (Connection Pool) kurmak için

# Proje dizinindeki .env dosyasını bulur ve içindeki anahtar=değer çiftlerini sisteme yükler.
# Eğer Docker içinde gerçek ortam değişkenleri (env) verilmişse onları bozmaz.
load_dotenv()


def _require_env(name: str) -> str:
    """Zorunlu veritabanı şifresini ortam değişkeninden okur; yoksa uygulamayı durdurur."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Kritik ortam değişkeni eksik: '{name}'. "
            "Lütfen '.env.example' şablonuna bakarak '.env' dosyasında tanımlayın."
        )
    return value


# PostgreSQL Veritabanı Bağlantı Ayarları
# os.getenv("ANAHTAR", "VARSAYILAN"): Şifre dışı bağlantıları .env'den okur.
# Gizli şifre (DB_PASSWORD) ise güvenlik gereği varsayılan değer almaz (_require_env).
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),          # Veritabanı sunucu adresi (Docker'da servis adı, lokalde localhost)
    "port": int(os.getenv("DB_PORT", "5432")),          # PostgreSQL portu (metin olarak geldiği için int'e çevrilir)
    "user": os.getenv("DB_USER", "postgres"),           # Yetkili veritabanı kullanıcısı
    "password": _require_env("DB_PASSWORD"),            # Gizli veritabanı şifresi (kodda sabitlenmez)
    "database": os.getenv("DB_NAME", "churn_db")        # Kullanılacak veritabanı adı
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
        pool_recycle=1800,   # 1800 saniyede (30 dakika) bir eski bağlantıları kapatıp taze bağlantı açar (bellek sızıntısını önler)
        connect_args={"connect_timeout": 2},  # PostgreSQL kapalıysa 20+ sn asılı kalmadan 2 saniyede hızlıca hata döner
    )
