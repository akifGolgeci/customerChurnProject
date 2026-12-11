"""
==============================================================================
JWT TOKEN ÜRETİM VE DOĞRULAMA YARDIMCILARI (src/security/jwt_utils.py)
==============================================================================
JWT (JSON Web Token) Nedir?
Kullanıcı giriş yaptığında sunucunun imzalayıp verdiği dijital giriş kartıdır.
3 parçadan oluşur: Header.Payload.Signature (noktalarla ayrılmış Base64 metni).
- Header   : Hangi imzalama algoritmasının kullanıldığını yazar (bizde HS256).
- Payload  : Token içinde taşınan bilgiler ("claim" denir): kimlik, rol, süre.
- Signature: Sunucudaki gizli anahtar (JWT_SECRET_KEY) ile üretilen mühürdür.
             Biri token'ın içindeki rolü "analyst"tan "admin"e elle değiştirirse
             imza tutmaz ve sunucu token'ı anında reddeder!

Önemli: JWT şifreli değildir (okunabilir), ama İMZALIDIR (değiştirilemez).
Bu yüzden token içinde asla şifre veya hassas sır konmaz, sadece ID ve rol taşınır.
==============================================================================
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt

from src.config.security_config import SECURITY_CONFIG
from src.exceptions.exceptions import UnauthorizedError


def create_access_token(
    user_id: int,
    username: str,
    role: str,
    session_start: Optional[int] = None,
) -> str:
    """
    Kullanıcı kimliği, rolü ve oturum başlangıç zamanını içeren imzalı HS256 JWT token üretir.
    - Hareketsizlik süresi (varsayılan 15 dk) her aktif istekte ileri kaydırılır (Sliding Session).
    - Mutlak oturum üst sınırı (varsayılan 120 dk) ilk giriş anı (`session_start`) üzerinden hesaplanır.
    """
    # Token zaman damgaları her zaman UTC saat diliminde hesaplanır
    now = datetime.now(timezone.utc)

    # İlk girişte `session_start` verilmez, şu anki UTC Unix timestamp kaydedilir.
    # Token yenilenirken ise ilk giriş anı korunur ki mutlak 2 saat sınırı delinmesin.
    start_ts = int(now.timestamp()) if session_start is None else int(session_start)
    absolute_exp = datetime.fromtimestamp(start_ts, tz=timezone.utc) + timedelta(
        minutes=SECURITY_CONFIG["jwt_absolute_timeout_minutes"]
    )

    # .env'deki JWT_EXPIRATION_MINUTES (varsayılan 15 dk, mutlak üst sınır 120 dk)
    sliding_exp = now + timedelta(minutes=SECURITY_CONFIG["jwt_expiration_minutes"])

    # İkisinden hangisi daha erkense onu al (2 saat sınırına yaklaşıldığında 15 dk taşmaz)
    expires_at = min(sliding_exp, absolute_exp)

    # Payload (Token içinde taşınacak kart bilgileri / claims):
    payload: Dict[str, Any] = {
        "sub": str(user_id),        # "Subject" -> JWT standardında kullanıcının benzersiz kimliği
        "username": username,       # Kullanıcının giriş adı (ör: "admin" veya "analyst")
        "role": role,               # Yetki rolü ("admin" veya "analyst")
        "session_start": start_ts,  # İlk oturum başlangıcı (mutlak 120 dk kontrolü için)
        "iat": now,                 # "Issued At" -> Token'ın üretildiği an
        "exp": expires_at,          # "Expiration" -> Token'ın geçersiz olacağı son tarih
    }

    # Gizli anahtar (JWT_SECRET_KEY) + HS256 algoritmasıyla token'ı imzala ve string döndür
    return jwt.encode(
        payload,
        SECURITY_CONFIG["jwt_secret_key"],
        algorithm=SECURITY_CONFIG["jwt_algorithm"],
    )


def maybe_refresh_token(
    user_id: int,
    username: str,
    role: str,
    session_start: int,
) -> Optional[str]:
    """
    Aktif kullanıcı için kayan oturum (Sliding Session) token'ı üretir.
    Mutlak oturum süresi (`jwt_absolute_timeout_minutes`) dolmuşsa yeni token üretmez (`None`).
    """
    now = datetime.now(timezone.utc)
    absolute_exp = datetime.fromtimestamp(int(session_start), tz=timezone.utc) + timedelta(
        minutes=SECURITY_CONFIG["jwt_absolute_timeout_minutes"]
    )
    if now >= absolute_exp:
        return None

    return create_access_token(
        user_id=user_id,
        username=username,
        role=role,
        session_start=int(session_start),
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """
    Gelen JWT token'ın imzasını ve geçerlilik süresini doğrular.
    Süresi dolmuş veya kurcalanmışsa 401 UnauthorizedError fırlatır.
    """
    try:
        # jwt.decode iki şeyi aynı anda kontrol eder:
        # 1. İmza gerçekten bizim JWT_SECRET_KEY ile mi atılmış? (Kurcalanmışsa hata!)
        # 2. `exp` süresi şu anki UTC saatinden büyük mü? (Süresi dolmuşsa hata!)
        # algorithms=[...] liste olarak verilir; böylece güvensiz "none" alg saldırısı engellenir.
        decoded = jwt.decode(
            token,
            SECURITY_CONFIG["jwt_secret_key"],
            algorithms=[SECURITY_CONFIG["jwt_algorithm"]],
        )
        return dict(decoded)
    except jwt.ExpiredSignatureError:
        # İmza doğru ama token'ın 15 dakikalık hareketsizlik veya 2 saatlik mutlak süresi dolmuş -> 401
        raise UnauthorizedError("Oturum süreniz doldu. Lütfen tekrar giriş yapın.")
    except jwt.InvalidTokenError:
        # Token bozuk, eksik, yanlış anahtarla imzalanmış veya değiştirilmiş -> 401
        raise UnauthorizedError("Geçersiz oturum belirteci.")
