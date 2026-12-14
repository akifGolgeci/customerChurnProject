"""
==============================================================================
JWT ACCESS TOKEN & REFRESH TOKEN YARDIMCILARI (src/security/jwt_utils.py)
==============================================================================
JWT (JSON Web Token) Nedir?
Kullanıcı giriş yaptığında sunucunun imzalayıp verdiği kısa ömürlü dijital
giriş kartıdır (Access Token — varsayılan 15 dk).
3 parçadan oluşur: Header.Payload.Signature (noktalarla ayrılmış Base64 metni).
- Header   : Hangi imzalama algoritmasının kullanıldığını yazar (bizde HS256).
- Payload  : Token içinde taşınan bilgiler ("claim" denir): kimlik, rol, tür, süre.
- Signature: Sunucudaki gizli anahtar (JWT_SECRET_KEY) ile üretilen mühürdür.
             Biri token'ın içindeki rolü "analyst"tan "admin"e elle değiştirirse
             imza tutmaz ve sunucu token'ı anında reddeder!

Refresh Token (Yenileme Belirteci — varsayılan 24 saat / 1440 dk) Nasıl Çalışır?
- Access Token 15 dakika sonra dolduğunda kullanıcıyı ekrandan atmamak için
  istemci elindeki rastgele, kriptografik olarak güvenli Refresh Token'ı
  `POST /api/auth/refresh` ucuna gönderir.
- Veritabanında (`refresh_tokens` tablosu) ham token değil, yalnızca tek yönlü
  SHA-256 özeti (`token_hash`) tutulur; böylece DB sızıntısında bile token
  çalınamaz.
- Token Rotation: Her yenilemede eski Refresh Token iptal edilir ve yerine yeni
  bir Access (15 dk) + Refresh Token (24 saat) çifti verilir.
==============================================================================
"""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Any, Dict, Tuple

import jwt

from src.config.security_config import SECURITY_CONFIG
from src.exceptions.exceptions import UnauthorizedError


def create_access_token(
    user_id: int,
    username: str,
    role: str,
) -> str:
    """
    Kullanıcı kimliği ve rolünü içeren kısa ömürlü (varsayılan 15 dk)
    imzalı HS256 JWT Access Token üretir.
    """
    # Token zaman damgaları her zaman UTC saat diliminde hesaplanır
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=SECURITY_CONFIG["jwt_expiration_minutes"])

    # Payload (Token içinde taşınacak kart bilgileri / claims):
    payload: Dict[str, Any] = {
        "type": "access",     # Token türü karışıklığını önlemek için açık tip etiketi
        "sub": str(user_id),  # "Subject" -> JWT standardında kullanıcının benzersiz kimliği
        "username": username, # Kullanıcının giriş adı (ör: "admin" veya "analyst")
        "role": role,         # Yetki rolü ("admin" veya "analyst")
        "iat": now,           # "Issued At" -> Token'ın üretildiği an
        "exp": expires_at,    # "Expiration" -> Token'ın geçersiz olacağı son tarih (15 dk)
    }

    # Gizli anahtar (JWT_SECRET_KEY) + HS256 algoritmasıyla token'ı imzala ve string döndür
    return jwt.encode(
        payload,
        SECURITY_CONFIG["jwt_secret_key"],
        algorithm=SECURITY_CONFIG["jwt_algorithm"],
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """
    Gelen JWT Access Token'ın imzasını, türünü ve geçerlilik süresini doğrular.
    Süresi dolmuş, türü yanlış veya kurcalanmışsa 401 UnauthorizedError fırlatır.
    """
    try:
        # jwt.decode iki şeyi aynı anda kontrol eder:
        # 1. İmza gerçekten bizim JWT_SECRET_KEY ile mi atılmış? (Kurcalanmışsa hata!)
        # 2. `exp` süresi şu anki UTC saatinden büyük mü? (15 dk dolmuşsa hata!)
        # algorithms=[...] liste olarak verilir; böylece güvensiz "none" alg saldırısı engellenir.
        decoded = jwt.decode(
            token,
            SECURITY_CONFIG["jwt_secret_key"],
            algorithms=[SECURITY_CONFIG["jwt_algorithm"]],
        )
        if decoded.get("type", "access") != "access":
            raise UnauthorizedError("Geçersiz erişim belirteci türü.")
        return dict(decoded)
    except jwt.ExpiredSignatureError:
        # İmza doğru ama Access Token'ın 15 dakikalık süresi dolmuş -> 401
        raise UnauthorizedError("Oturum süreniz doldu. Lütfen token yenileyin veya tekrar giriş yapın.")
    except jwt.InvalidTokenError:
        # Token bozuk, eksik, yanlış anahtarla imzalanmış veya değiştirilmiş -> 401
        raise UnauthorizedError("Geçersiz oturum belirteci.")


def hash_refresh_token(raw_token: str) -> str:
    """
    Ham Refresh Token metninin veritabanında güvenle saklanması için
    64 karakterlik tek yönlü SHA-256 hex özetini üretir.
    """
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> Tuple[str, str]:
    """
    Kriptografik olarak güvenli, tahmin edilemez bir opaque Refresh Token üretir.
    Dönüş: `(ham_token, sha256_token_hash)`.
    Ham token yalnızca istemciye verilir; veritabanına sadece `sha256_token_hash` yazılır.
    """
    raw_token = secrets.token_urlsafe(48)
    return raw_token, hash_refresh_token(raw_token)
