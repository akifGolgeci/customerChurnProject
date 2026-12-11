"""
==============================================================================
HTTP GÜVENLİK BAŞLIKLARI (src/security/headers.py)
==============================================================================
Backend'den dönen her HTTP cevabına ekstra koruyucu başlıklar (Response Headers)
ekler. İstemci (tarayıcı) bu kurallara uymak zorundadır.
==============================================================================
"""

from flask import Flask, Response, g

from src.security.jwt_utils import maybe_refresh_token


def register_security_headers(app: Flask) -> None:
    """Her HTTP cevabından sonra standart güvenlik başlıklarını ekler."""

    # `@app.after_request`: Flask'ta bir endpoint cevabı ürettikten hemen sonra,
    # yanıt kullanıcıya gönderilmeden önce otomatik çalışan kancadır (hook).
    @app.after_request
    def _add_security_headers(response: Response) -> Response:
        # `setdefault`: Başlık zaten yoksa ekler, varsa üzerine yazmaz.

        # 1. MIME Sniffing Koruması:
        # Tarayıcının "bu JSON/metin dosyasının içinde acaba JavaScript kodu mu var?"
        # diyerek dosya türünü tahmin edip çalıştırmasını engeller.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")

        # 2. Clickjacking Koruması:
        # Başka bir zararlı sitenin bizim sayfayı gizli bir <iframe> içine gömüp
        # kullanıcıyı fark ettirmeden butonlara tıklatmasını engeller.
        response.headers.setdefault("X-Frame-Options", "DENY")

        # 3. Referrer Gizliliği:
        # Kullanıcı başka bir bağlantıya geçtiğinde geldiği sayfa URL'sinin dışarıya
        # sızmasını önler.
        response.headers.setdefault("Referrer-Policy", "no-referrer")

        # 4. Sliding Session (Kayan Oturum) Token Yenileme:
        # Kullanıcı kimliği doğrulanmış (`g.current_user` dolu) ve istek başarılıysa (2xx/3xx),
        # hareketsizlik sayacını 30 dk sıfırlayan taze bir token üretip `X-Refreshed-Token`
        # başlığıyla istemciye gönder. `/api/health` gibi halka açık endpoint'lerde
        # `g.current_user` oluşmadığı için arka plan sağlık kontrolleri oturumu sonsuz uzatmaz.
        current_user = getattr(g, "current_user", None)
        session_start = getattr(g, "session_start", None)
        if current_user and session_start and 200 <= response.status_code < 400:
            refreshed_token = maybe_refresh_token(
                user_id=current_user["user_id"],
                username=current_user["username"],
                role=current_user["role"],
                session_start=session_start,
            )
            if refreshed_token:
                response.headers["X-Refreshed-Token"] = refreshed_token

        return response
