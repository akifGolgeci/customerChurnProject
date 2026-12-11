"""
==============================================================================
GLOBAL HATA YAKALAYICILAR (src/exceptions/error_handlers.py)
==============================================================================
Java Spring Boot'taki @ControllerAdvice yapısının Flask karşılığıdır.
Controller ve Service katmanlarından fırlatılan tüm hataları tek merkezden
yakalayıp istemciye standart JSON formatında yanıt döner.
==============================================================================
"""

from datetime import datetime, timezone
from flask import Flask, jsonify
from pydantic import ValidationError

from src.dtos.error_dto import ErrorResponseDTO, FieldErrorDTO
from src.exceptions.exceptions import AppBaseException
from src.config.logger import get_logger

logger = get_logger(__name__)


def _build_error_response(
    status_code: int,
    error_code: str,
    message: str,
    errors: list[FieldErrorDTO] | None = None,
):
    """Tüm hataları tek merkezde ErrorResponseDTO şemasına sarıp Flask JSON yanıtı üretir."""
    dto = ErrorResponseDTO(
        status_code=status_code,
        error_code=error_code,
        message=message,
        errors=errors,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    return jsonify(dto.model_dump(exclude_none=True)), status_code


def register_global_error_handlers(app: Flask) -> None:
    """
    Java Spring Boot'taki @ControllerAdvice karşılığıdır.
    Controller ve Service katmanlarından fırlatılan tüm hataları tek merkezden yakalar.
    """

    @app.errorhandler(AppBaseException)
    def handle_app_exception(error: AppBaseException):
        logger.warning(f"[{error.error_code}] HTTP {error.status_code} - {error.message}")
        return _build_error_response(error.status_code, error.error_code, error.message)

    @app.errorhandler(ValidationError)
    def handle_pydantic_validation_error(error: ValidationError):
        """DTO validasyonundaki TÜM alan hatalarını toplayıp ErrorResponseDTO.errors içinde HTTP 400 döner."""
        field_errors = [
            FieldErrorDTO(
                field=".".join(str(loc) for loc in err.get("loc", [])) or "body",
                message=err.get("msg", "Geçersiz değer"),
            )
            for err in error.errors()
        ]
        logger.warning(f"DTO Doğrulama Hatası: {[e.model_dump() for e in field_errors]}")
        return _build_error_response(
            status_code=400,
            error_code="VALIDATION_ERROR",
            message="Gönderilen veriler doğrulama kurallarından geçemedi.",
            errors=field_errors,
        )

    @app.errorhandler(404)
    def handle_not_found(error):
        return _build_error_response(
            status_code=404,
            error_code="ENDPOINT_NOT_FOUND",
            message="İstenen API adresi bulunamadı. Dokümantasyon için /apidocs adresini kullanın.",
        )

    @app.errorhandler(405)
    def handle_method_not_allowed(error):
        return _build_error_response(
            status_code=405,
            error_code="METHOD_NOT_ALLOWED",
            message="Bu endpoint için kullanılan HTTP metodu desteklenmiyor.",
        )

    @app.errorhandler(429)
    def handle_rate_limit_exceeded(error):
        return _build_error_response(
            status_code=429,
            error_code="RATE_LIMIT_EXCEEDED",
            message="Çok fazla istek gönderildi. Lütfen kısa bir süre bekleyip tekrar deneyin.",
        )

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error: Exception):
        """Beklenmeyen sistem hatalarında iç detayları gizler, sunucu loguna yazar."""
        logger.exception(f"Beklenmeyen sistem hatası: {error}")
        return _build_error_response(
            status_code=500,
            error_code="INTERNAL_SERVER_ERROR",
            message="Sunucu tarafında beklenmeyen bir hata oluştu.",
        )
