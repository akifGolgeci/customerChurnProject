"""
==============================================================================
ORTAK ZORUNLU ORTAM DEĞİŞKENİ OKUYUCU (src/config/env_utils.py)
==============================================================================
Veritabanı ve güvenlik yapılandırmalarında gizli anahtar/şifrelerin
kod içinde varsayılan değerle sabitlenmesini önler (DRY + Fail-Fast).
==============================================================================
"""

import os


def require_env(name: str) -> str:
    """Zorunlu gizli ortam değişkenini okur; eksik veya boşsa fail-fast hata fırlatır."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Kritik ortam değişkeni eksik: '{name}'. "
            "Lütfen '.env.example' şablonuna bakarak '.env' dosyasında tanımlayın."
        )
    return value
