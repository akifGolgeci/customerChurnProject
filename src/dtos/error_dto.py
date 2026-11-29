"""
==============================================================================
HATA YANIT DTO SINIFLARI (src/dtos/error_dto.py)
==============================================================================
Java Spring Boot'taki standart ErrorResponse / FieldError DTO yapısının
Pydantic v2 karşılığıdır. Global Exception Handler (error_handlers.py)
tarafından yakalanan tüm hatalar istemciye tek tip bu şemada döndürülür.
==============================================================================
"""

from typing import List, Optional
from pydantic import BaseModel


class FieldErrorDTO(BaseModel):
    """Tek bir alandaki doğrulama hatasını temsil eder."""
    field: str      # Hatanın oluştuğu alan adı (örn: "page", "tc_no", "balance")
    message: str    # Alanın neden reddedildiğini açıklayan mesaj


class ErrorResponseDTO(BaseModel):
    """Tüm API hataları için standart JSON yanıt şeması."""
    status_code: int                                # HTTP durum kodu (400, 404, 409, 500 vb.)
    error_code: str                                 # Makine tarafından okunabilir kısa hata kodu
    message: str                                    # Genel hata açıklaması
    errors: Optional[List[FieldErrorDTO]] = None    # Çoklu doğrulama hatalarının listesi (varsa)
    timestamp: str                                  # Hatanın oluştuğu UTC zaman damgası
