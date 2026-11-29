import os
from dotenv import load_dotenv

load_dotenv()

# Redis Önbellek (Cache) Ayarları
REDIS_CONFIG = {
    "host": os.getenv("REDIS_HOST", "localhost"),               # Redis sunucu adresi
    "port": int(os.getenv("REDIS_PORT", "6379")),               # Redis varsayılan portu (6379)
    "ttl_seconds": int(os.getenv("CACHE_TTL_SECONDS", "300"))   # Önbellekteki verinin yaşam süresi (300 sn = 5 dk sonra silinir)
}
