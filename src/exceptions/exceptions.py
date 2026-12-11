"""
==============================================================================
MERKEZİ ÖZEL HATA SINIFLARI (exceptions.py)
==============================================================================
Java Spring Boot'taki @ControllerAdvice mantığının Python altyapısıdır.
Repository veya Service katmanlarında her seferinde HTTP 404/409/500 döndürmek yerine
sadece ilgili anlamlı hatayı fırlatırız (raise). src/exceptions/error_handlers.py içindeki Global Error Handler
bu hataları yakalayıp istemciye tek tip standart JSON formatında cevap döner.
==============================================================================
"""


class AppBaseException(Exception):
    """Tüm uygulama hatalarının miras aldığı ana (base) hata sınıfı."""
    def __init__(self, message: str, status_code: int = 500, error_code: str = "INTERNAL_ERROR"):
        super().__init__(message)
        self.message = message          # Kullanıcıya veya geliştiriciye gösterilecek anlaşılır hata mesajı
        self.status_code = status_code  # HTTP durum kodu (400, 404, 409, 500 vb.)
        self.error_code = error_code    # Makine tarafından okunabilir kısa hata kodu


class CustomerNotFoundError(AppBaseException):
    """Aranan müşteri T.C. No veya ID ile veritabanında bulunamadığında fırlatılır (HTTP 404)."""
    def __init__(self, message: str = "Belirtilen bilgilere sahip müşteri bulunamadı."):
        super().__init__(message=message, status_code=404, error_code="CUSTOMER_NOT_FOUND")


class DuplicateTcNoError(AppBaseException):
    """Sistemde zaten kayıtlı olan bir T.C. Kimlik Numarası tekrar eklenmeye çalışıldığında fırlatılır (HTTP 409)."""
    def __init__(self, message: str = "Bu T.C. Kimlik Numarası ile kayıtlı bir müşteri zaten mevcut."):
        super().__init__(message=message, status_code=409, error_code="DUPLICATE_TC_NO")


class BusinessValidationError(AppBaseException):
    """İş kurallarına aykırı bir istek geldiğinde fırlatılır (HTTP 400)."""
    def __init__(self, message: str = "Geçersiz veya eksik iş verisi gönderildi."):
        super().__init__(message=message, status_code=400, error_code="BUSINESS_VALIDATION_ERROR")


class ModelNotLoadedError(AppBaseException):
    """XGBoost model dosyası (.joblib) diskte bulunamazsa veya RAM'e yüklenemezse fırlatılır (HTTP 503)."""
    def __init__(self, message: str = "Yapay zeka tahmin modeli şu anda kullanılamıyor."):
        super().__init__(message=message, status_code=503, error_code="MODEL_UNAVAILABLE")


class DatabaseOperationError(AppBaseException):
    """Beklenmeyen bir PostgreSQL bağlantı veya sorgu hatası oluştuğunda fırlatılır (HTTP 500)."""
    def __init__(self, message: str = "Veritabanı işlemi sırasında teknik bir hata oluştu."):
        super().__init__(message=message, status_code=500, error_code="DATABASE_ERROR")


class UnauthorizedError(AppBaseException):
    """Geçerli bir JWT Bearer token gönderilmediğinde veya süresi dolduğunda fırlatılır (HTTP 401)."""
    def __init__(
        self,
        message: str = "Kimlik doğrulama başarısız. Geçerli bir oturum belirteci (Bearer Token) gereklidir.",
    ):
        super().__init__(message=message, status_code=401, error_code="UNAUTHORIZED")


class ForbiddenError(AppBaseException):
    """Kullanıcı oturum açmış ancak bu işlem için gerekli role sahip değilse fırlatılır (HTTP 403)."""
    def __init__(
        self,
        message: str = "Bu işlemi gerçekleştirmek için yeterli yetkiniz bulunmamaktadır.",
    ):
        super().__init__(message=message, status_code=403, error_code="FORBIDDEN")
