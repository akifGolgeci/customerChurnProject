"""
==============================================================================
HTTP GÜVENLİK BAŞLIKLARI (src/security/headers.py)
==============================================================================
Backend'den dönen her HTTP cevabına ekstra koruyucu başlıklar (Response Headers)
ekler. İstemci (tarayıcı) bu kurallara uymak zorundadır.
==============================================================================
"""

from flask import Flask, Response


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

        return response
