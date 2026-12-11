"""
==============================================================================
GÜVENLİK VE JWT YAPILANDIRMASI (src/config/security_config.py)
==============================================================================
JWT imza anahtarı, token geçerlilik süresi, izin verilen CORS kökenleri ve
ilk kurulumda oluşturulacak varsayılan kullanıcı şifrelerini `.env` üzerinden
okur ve tek merkezde toplar.
==============================================================================
"""

import os

from dotenv import load_dotenv

from src.config.logger import get_logger

load_dotenv()
logger = get_logger(__name__)


def _require_env(name: str) -> str:
    """Zorunlu gizli ortam değişkenini okur; eksik veya boşsa fail-fast hata fırlatır."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Kritik ortam değişkeni eksik: '{name}'. "
            "Lütfen '.env.example' şablonuna bakarak '.env' dosyasında tanımlayın."
        )
    return value


_jwt_secret = _require_env("JWT_SECRET_KEY")
if len(_jwt_secret) < 32:
    logger.warning(
        "JWT_SECRET_KEY 32 karakterden kısa! Production ortamında en az 32 karakter kullanın."
    )

_raw_origins = os.getenv(
    "CORS_ORIGINS", "http://localhost:8501,http://127.0.0.1:8501"
)
_cors_origins = [origin.strip() for origin in _raw_origins.split(",") if origin.strip()]

SECURITY_CONFIG = {
    "jwt_secret_key": _jwt_secret,
    "jwt_algorithm": "HS256",
    "jwt_expiration_minutes": int(os.getenv("JWT_EXPIRATION_MINUTES", "30")),
    # Kayan oturum (sliding session) olsa bile kullanıcının toplam açık kalabileceği mutlak üst sınır (dk)
    "jwt_absolute_timeout_minutes": int(os.getenv("JWT_ABSOLUTE_TIMEOUT_MINUTES", "120")),
    "cors_origins": _cors_origins or ["http://localhost:8501"],
    "default_admin_password": _require_env("DEFAULT_ADMIN_PASSWORD"),
    "default_analyst_password": _require_env("DEFAULT_ANALYST_PASSWORD"),
}
