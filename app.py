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

from flask import Flask, jsonify
from flask_cors import CORS
from flask_swagger_ui import get_swaggerui_blueprint

from src.cache.redis_client import RedisCacheClient
from src.controllers.auth_controller import create_auth_blueprint
from src.controllers.customer_controller import create_customer_blueprint
from src.config.api_config import API_CONFIG
from src.config.db_config import get_db_engine
from src.config.logger import get_logger
from src.config.security_config import SECURITY_CONFIG
from src.config.swagger_spec import build_openapi_spec
from src.exceptions.error_handlers import register_global_error_handlers
from src.repositories.customer_repository import CustomerRepository
from src.repositories.refresh_token_repository import RefreshTokenRepository
from src.repositories.user_repository import UserRepository
from src.security.headers import register_security_headers
from src.security.rate_limiter import create_rate_limiter
from src.services.auth_service import AuthService
from src.services.churn_service import ChurnService
from src.services.customer_service import CustomerService

logger = get_logger(__name__)

SWAGGER_URL = "/apidocs"
OPENAPI_SPEC_URL = "/api/openapi.json"


def create_app() -> Flask:
    """Flask Uygulama Fabrikası (Application Factory Pattern)."""
    app = Flask(__name__)

    # Türkçe karakterlerin (İstanbul, Yüksek vb.) \u0130 yerine doğrudan UTF-8 görünmesini sağlar
    app.json.ensure_ascii = False

    # Yalnızca .env içinde izin verilen Frontend kökenlerine CORS izni verir
    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": SECURITY_CONFIG["cors_origins"],
            }
        },
    )

    # 1. Singleton Altyapı Bileşenlerini Başlat (Uygulama boyunca 1'er kopya)
    logger.info("Sistem bileşenleri başlatılıyor...")
    db_engine = get_db_engine()
    cache_client = RedisCacheClient()
    churn_service = ChurnService()

    # 2. Constructor Injection ile Katmanları Birbirine Bağla (Repo -> Service -> Controller)
    customer_repository = CustomerRepository(engine=db_engine)
    user_repository = UserRepository(engine=db_engine)
    refresh_token_repository = RefreshTokenRepository(engine=db_engine)
    customer_service = CustomerService(
        repository=customer_repository,
        cache=cache_client,
        churn_service=churn_service,
    )
    auth_service = AuthService(
        user_repository=user_repository,
        refresh_token_repository=refresh_token_repository,
    )

    # 3. Rate Limiter, Güvenlik Başlıkları ve API Blueprint'lerini Kaydet
    limiter = create_rate_limiter(app=app, cache_client=cache_client)
    register_security_headers(app)

    auth_bp = create_auth_blueprint(auth_service=auth_service, limiter=limiter)
    customer_bp = create_customer_blueprint(
        customer_service=customer_service,
        churn_service=churn_service,
        repository=customer_repository,
        cache=cache_client,
    )
    app.register_blueprint(auth_bp)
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
    register_global_error_handlers(app)

    logger.info("Flask REST API ve Swagger UI (/apidocs) başarıyla hazırlandı.")
    return app


if __name__ == "__main__":
    flask_app = create_app()
    host = API_CONFIG["host"]
    port = API_CONFIG["port"]
    logger.info(f"Sunucu başlatılıyor -> http://localhost:{port}/apidocs")
    flask_app.run(host=host, port=port, debug=False)
