"""
==============================================================================
UYGULAMA ANA BAŞLATICISI - FLASK SUNUCUSU (app.py)
==============================================================================
Spring Boot'taki @SpringBootApplication + @ControllerAdvice yapısının karşılığıdır:
1. Singleton Bağımlılıkları (PostgreSQL Pool, Redis Cache, XGBoost Modeli) 1 kez başlatır.
2. Constructor Injection ile Repository -> Service -> Controller zincirini bağlar.
3. Global Exception Handler ile tüm hataları tek merkezden yakalayıp standart JSON döner.
4. CORS'u aktif eder ve /apidocs adresinde interaktif Swagger UI yayınlar.
==============================================================================
"""

from datetime import datetime, timezone
from flask import Flask, jsonify
from flask_cors import CORS
from flask_swagger_ui import get_swaggerui_blueprint
from pydantic import ValidationError

from cache.redis_client import RedisCacheClient
from controllers.customer_controller import create_customer_blueprint
from db_config import API_CONFIG, get_db_engine
from exceptions import AppBaseException
from logger import get_logger
from repositories.customer_repository import CustomerRepository
from services.churn_service import ChurnService
from services.customer_service import CustomerService
from swagger_spec import build_openapi_spec

logger = get_logger(__name__)

SWAGGER_URL = "/apidocs"
OPENAPI_SPEC_URL = "/api/openapi.json"


def _register_global_error_handlers(app: Flask) -> None:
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


def create_app() -> Flask:
    """Flask Uygulama Fabrikası (Application Factory Pattern)."""
    app = Flask(__name__)

    # Türkçe karakterlerin (İstanbul, Yüksek vb.) \u0130 yerine doğrudan UTF-8 görünmesini sağlar
    app.json.ensure_ascii = False

    # Farklı portlarda çalışacak Frontend (HTML/JS veya Streamlit) isteklerine izin verir
    CORS(app)

    # 1. Singleton Altyapı Bileşenlerini Başlat (Uygulama boyunca 1'er kopya)
    logger.info("Sistem bileşenleri başlatılıyor...")
    db_engine = get_db_engine()
    cache_client = RedisCacheClient()
    churn_service = ChurnService()

    # 2. Constructor Injection ile Katmanları Birbirine Bağla (Repo -> Service -> Controller)
    customer_repository = CustomerRepository(engine=db_engine)
    customer_service = CustomerService(
        repository=customer_repository,
        cache=cache_client,
        churn_service=churn_service,
    )

    # 3. API Blueprint'ini Kaydet
    customer_bp = create_customer_blueprint(
        customer_service=customer_service,
        churn_service=churn_service,
        repository=customer_repository,
        cache=cache_client,
    )
    app.register_blueprint(customer_bp)

    # 4. OpenAPI JSON Şemasını ve Swagger UI'ı (/apidocs) Yayınla
    openapi_spec = build_openapi_spec()

    @app.route(OPENAPI_SPEC_URL, methods=["GET"])
    def serve_openapi_spec():
        return jsonify(openapi_spec), 200

    swaggerui_bp = get_swaggerui_blueprint(
        SWAGGER_URL,
        OPENAPI_SPEC_URL,
        config={"app_name": "Bank Churn Prediction API"},
    )
    app.register_blueprint(swaggerui_bp, url_prefix=SWAGGER_URL)

    # Kök dizin bilgilendirmesi
    @app.route("/", methods=["GET"])
    def root_info():
        return jsonify({
            "service": "Bank Customer Churn Prediction API",
            "swagger_ui": "/apidocs",
            "health_check": "/api/health",
        }), 200

    # 5. Global Hata Yakalayıcıları Kaydet
    _register_global_error_handlers(app)

    logger.info("Flask REST API ve Swagger UI (/apidocs) başarıyla hazırlandı.")
    return app


if __name__ == "__main__":
    flask_app = create_app()
    host = API_CONFIG["host"]
    port = API_CONFIG["port"]
    logger.info(f"Sunucu başlatılıyor -> http://localhost:{port}/apidocs")
    flask_app.run(host=host, port=port, debug=False)
