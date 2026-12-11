"""
==============================================================================
KİMLİK DOĞRULAMA VE YETKİLENDİRME DEKORATÖRLERİ (src/security/decorators.py)
==============================================================================
Java Spring Security'deki @PreAuthorize mantığının Flask karşılığıdır.
Controller fonksiyonlarının üstüne `@require_auth` veya `@require_roles("admin")`
yazarak her fonksiyonun içine tekrar tekrar token kontrol kodu yazmaktan kurtuluruz.

Dekoratör (Decorator) Nasıl Çalışır?
`@require_auth` yazdığımızda Flask aslında asıl endpoint fonksiyonunu bir
`wrapper` (sarıcı) fonksiyonun içine koyar. İstek geldiğinde ÖNCE `wrapper`
çalışır; token geçerliyse asıl fonksiyonu (`view_func`) çağırır, değilse
401/403 hatasını fırlatıp kapıda durdurur.

401 vs 403 Farkı (Mülakatta Çok Sorulur!):
- 401 Unauthorized : "Sen kimsin bilmiyorum" (Token yok, bozuk veya süresi dolmuş).
- 403 Forbidden    : "Seni tanıyorum (ör. analyst'sin) ama bu odaya girme yetkin yok".
==============================================================================
"""

from functools import wraps
from typing import Any, Callable, Dict

from flask import g, request

from src.exceptions.exceptions import ForbiddenError, UnauthorizedError
from src.security.jwt_utils import decode_access_token


def _extract_and_verify_user() -> Dict[str, Any]:
    """
    HTTP Authorization header'ından `Bearer <token>` bilgisini okur,
    doğrular ve Flask istek bağlamına (`g.current_user`) yazar.
    """
    # İstemcinin gönderdiği HTTP başlıklarından Authorization satırını oku
    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header:
        raise UnauthorizedError("Kimlik doğrulama başlığı (Authorization) eksik.")

    # Standart format: "Bearer eyJhbGciOiJIUzI1NiIs..."
    # split(" ", 1): İlk boşluktan en fazla 2 parçaya böler -> ["Bearer", "<token>"]
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise UnauthorizedError(
            "Geçersiz Authorization formatı. 'Bearer <token>' kullanılmalıdır."
        )

    # Token'ı çöz ve imza/süre kontrolünü yap (geçersizse burada 401 fırlatılır)
    payload = decode_access_token(parts[1].strip())

    # `flask.g` (Global Request Context) Nedir?
    # Yalnızca TEK bir HTTP isteği boyunca yaşayan geçici bir ceptir. İstek bitince
    # otomatik silinir. Token'dan çıkardığımız kullanıcı bilgilerini buraya koyarak
    # sonraki fonksiyonların (`get_current_user` gibi) doğrudan okuyabilmesini sağlarız.
    g.current_user = {
        "user_id": int(payload["sub"]),
        "username": payload["username"],
        "role": payload["role"],
    }
    # Sliding session (kayan oturum) için ilk giriş anını (Unix timestamp) sakla
    g.session_start = int(payload.get("session_start", payload.get("iat", 0)))
    return g.current_user


def require_auth(view_func: Callable) -> Callable:
    """Endpoint'e erişim için yalnızca geçerli oturum (admin veya analyst) ister."""
    # @wraps(view_func) NEDEN ŞARTTIR?
    # Kullanmazsak Flask tüm korumalı fonksiyonların adını `wrapper` sanır ve
    # "View function mapping is overwriting an existing endpoint function: wrapper"
    # hatasıyla çöker! @wraps orijinal fonksiyonun adını ve özelliklerini korur.
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        _extract_and_verify_user()
        # Token geçerliyse asıl controller fonksiyonunu çalıştır
        return view_func(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles: str) -> Callable:
    """
    Endpoint'e erişim için hem geçerli oturum hem de belirtilen rollerden birini ister.
    Örn: `@require_roles("admin")` yalnızca `role == "admin"` olanlara izin verir.
    """
    # Parametre alan dekoratör olduğu için 3 katlıdır:
    # 1. `require_roles("admin")` -> hangi rollerin girebileceğini alır
    # 2. `decorator(view_func)`   -> korunacak controller fonksiyonunu alır
    # 3. `wrapper(*args, **kwargs)` -> her HTTP isteğinde kontrolü çalıştırır
    def decorator(view_func: Callable) -> Callable:
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            # Önce kimlik doğrulaması (401 kontrolü)
            user = _extract_and_verify_user()
            # Kimlik tamam ama rol izinli listede değilse -> 403 Forbidden
            if user.get("role") not in allowed_roles:
                raise ForbiddenError(
                    "Bu işlemi gerçekleştirmek için yeterli yetkiniz bulunmamaktadır."
                )
            return view_func(*args, **kwargs)

        return wrapper

    return decorator
