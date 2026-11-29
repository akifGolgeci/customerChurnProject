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

from src.exceptions.exceptions import AppBaseException
from src.config.logger import get_logger

logger = get_logger(__name__)


def register_global_error_handlers(app: Flask) -> None:
    """
    Java Spring Boot'taki @ControllerAdvice karşılığıdır.
    Controller ve Service katmanlarından fırlatılan tüm hataları tek merkezden yakalar.
    """

    @app.errorhandler(AppBaseException)
    def handle_app_exception(error: AppBaseException):
        logger.warning(f"[{error.error_code}] HTTP {error.status_code} - {error.message}")
        return jsonify({
            "status_code": error.status_code,
            "error_code": error.error_code,
            "message": error.message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), error.status_code

    @app.errorhandler(ValidationError)
    def handle_pydantic_validation_error(error: ValidationError):
        """DTO validasyon hatalarını temiz, okunabilir alan bazlı listeye çevirip HTTP 400 döner."""
        details = []
        for err in error.errors():
            field_path = ".".join(str(loc) for loc in err.get("loc", [])) or "body"
            details.append({
                "field": field_path,
                "message": err.get("msg", "Geçersiz değer"),
            })
        logger.warning(f"DTO Doğrulama Hatası: {details}")
        return jsonify({
            "status_code": 400,
            "error_code": "VALIDATION_ERROR",
            "message": "Gönderilen veriler doğrulama kurallarından geçemedi.",
            "errors": details,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), 400

    @app.errorhandler(404)
    def handle_not_found(error):
        return jsonify({
            "status_code": 404,
            "error_code": "ENDPOINT_NOT_FOUND",
            "message": "İstenen API adresi bulunamadı. Dokümantasyon için /apidocs adresini kullanın.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), 404

    @app.errorhandler(405)
    def handle_method_not_allowed(error):
        return jsonify({
            "status_code": 405,
            "error_code": "METHOD_NOT_ALLOWED",
            "message": "Bu endpoint için kullanılan HTTP metodu desteklenmiyor.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), 405

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error: Exception):
        """Beklenmeyen sistem hatalarında iç detayları gizler, sunucu loguna yazar."""
        logger.exception(f"Beklenmeyen sistem hatası: {error}")
        return jsonify({
            "status_code": 500,
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": "Sunucu tarafında beklenmeyen bir hata oluştu.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }), 500
