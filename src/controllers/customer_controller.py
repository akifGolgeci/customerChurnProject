"""
==============================================================================
API KONTROL KATMANI - CONTROLLER (controllers/customer_controller.py)
==============================================================================
Spring Boot'taki @RestController sınıflarının Flask karşılığıdır.
Görevi yalnızca HTTP isteklerini karşılamak, gelen JSON'ları Pydantic DTO'ları ile
doğrulamak, ilgili Service metodunu çağırmak ve uygun HTTP durum kodunu (200, 201)
döndürmektir. İçinde asla SQL sorgusu veya iş mantığı bulunmaz.
==============================================================================
"""

from flask import Blueprint, jsonify, request
from src.cache.redis_client import RedisCacheClient
from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerListQueryDTO,
    CustomerUpdateRequestDTO,
    RiskyCustomersQueryDTO,
)
from src.dtos.prediction_dto import (
    PredictSimulationRequestDTO,
    PredictionHistoryQueryDTO,
)
from src.validations.validators import TC_NO_PATTERN
from src.exceptions.exceptions import BusinessValidationError
from src.repositories.customer_repository import CustomerRepository
from src.security.decorators import require_auth, require_roles
from src.services.churn_service import ChurnService
from src.services.customer_service import CustomerService


def _get_valid_json_body() -> dict:
    """
    Boş Body veya null gönderildiğinde sunucunun TypeError ile çökmesini önler.
    Geçerli bir JSON nesnesi (dict) gelmezse HTTP 400 fırlatır.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BusinessValidationError(
            "İstek gövdesi geçerli bir JSON nesnesi olmalıdır (Boş veya null gönderilemez)."
        )
    return data


def _extract_query_dict(*keys: str) -> dict:
    """
    URL query parametrelerinden gönderilmiş (boş olmayan) alanları sözlük olarak toplar.
    Böylece Pydantic Query DTO tüm hataları aynı anda yakalayıp toplu ValidationError fırlatabilir.
    """
    return {
        key: request.args.get(key).strip()
        for key in keys
        if request.args.get(key) is not None and request.args.get(key).strip() != ""
    }


def create_customer_blueprint(
    customer_service: CustomerService,
    churn_service: ChurnService,
    repository: CustomerRepository,
    cache: RedisCacheClient,
) -> Blueprint:
    """
    Bağımlılıkları (Dependency Injection) dışarıdan alarak tüm API uç noktalarını
    barındıran Flask Blueprint nesnesini oluşturur.
    """
    api_bp = Blueprint("customer_api", __name__, url_prefix="/api")

    # 1. SİSTEM SAĞLIK KONTROLÜ (Health Check)
    @api_bp.route("/health", methods=["GET"])
    def health_check():
        db_ok = repository.check_health()
        ml_ok = churn_service.is_ready()
        redis_ok = cache.is_healthy()

        # Redis kapalı olsa bile Fallback aktif olduğu için sistem ayakta sayılır (DEGRADED)
        overall_up = db_ok and ml_ok
        status_label = "UP" if (overall_up and redis_ok) else ("DEGRADED" if overall_up else "DOWN")
        http_code = 200 if overall_up else 503

        if db_ok and ml_ok and redis_ok:
            summary = "Tüm servisler (PostgreSQL, XGBoost, Redis) sorunsuz çalışıyor."
        elif db_ok and ml_ok and not redis_ok:
            summary = "Sistem çalışıyor (DEGRADED): Redis kapalı, sorgular PostgreSQL üzerinden devam ediyor."
        elif not db_ok and not redis_ok:
            summary = "Sistem çalışamıyor (DOWN): PostgreSQL ve Redis erişilemiyor (Docker konteynerlerini kontrol edin)."
        elif not db_ok:
            summary = "Sistem çalışamıyor (DOWN): PostgreSQL veritabanına erişilemiyor (Docker konteynerini başlatın)."
        else:
            summary = "Sistem çalışamıyor (DOWN): XGBoost modeli belleğe yüklenemedi."

        return jsonify({
            "status": status_label,
            "summary": summary,
            "components": {
                "postgresql": (
                    "Çalışıyor (UP)"
                    if db_ok
                    else "Kapalı / Erişilemiyor (PostgreSQL Docker konteynerini kontrol edin)"
                ),
                "xgboost_model": (
                    "Hazır (READY)"
                    if ml_ok
                    else "Yüklenemedi (models/*.joblib dosyalarını kontrol edin)"
                ),
                "redis_cache": (
                    "Çalışıyor (UP)"
                    if redis_ok
                    else "Kapalı / Erişilemiyor (PostgreSQL Fallback Aktif)"
                ),
            },
            "components_ok": {
                "postgresql": db_ok,
                "xgboost_model": ml_ok,
                "redis_cache": redis_ok,
            },
            # Frontend ve istemcilerin modelin gerçek risk eşiklerini dinamik okuması için
            "risk_thresholds": {
                "medium_min": 0.35,
                "high_min": round(churn_service.threshold, 4),
            },
        }), http_code

    # 2. TEKİL MÜŞTERİ SORGULAMA (T.C. No veya Müşteri ID ile) -> admin + analyst
    @api_bp.route("/customers/lookup", methods=["GET"])
    @require_auth
    def lookup_customer():
        raw_tc = request.args.get("tc_no")
        raw_id = request.args.get("customer_id")

        tc_no = raw_tc.strip() if raw_tc and raw_tc.strip() != "" else None
        id_str = raw_id.strip() if raw_id and raw_id.strip() != "" else None

        if tc_no and id_str:
            raise BusinessValidationError(
                "Lütfen T.C. Kimlik No veya Müşteri ID alanlarından yalnızca birini gönderin."
            )

        if tc_no is not None and not TC_NO_PATTERN.match(tc_no):
            raise BusinessValidationError(
                "T.C. Kimlik Numarası tam 11 haneli olmalı, sadece 0-9 rakamı içermeli ve 0 ile başlamamalıdır."
            )

        customer_id = None
        if id_str is not None:
            if not id_str.isdigit() or int(id_str) < 1:
                raise BusinessValidationError("Müşteri ID pozitif bir tam sayı olmalıdır.")
            customer_id = int(id_str)

        response_dto = customer_service.lookup_customer(tc_no=tc_no, customer_id=customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 3. MÜŞTERİNİN GEÇMİŞ TAHMİN TARİHÇESİ (Timeline + Paging) -> admin + analyst
    @api_bp.route("/customers/<int:customer_id>/history", methods=["GET"])
    @require_auth
    def get_customer_history(customer_id: int):
        query_dto = PredictionHistoryQueryDTO(**_extract_query_dict("page", "limit"))
        response_dto = customer_service.get_prediction_history(
            customer_id, page=query_dto.page, limit=query_dto.limit
        )
        return jsonify(response_dto.model_dump()), 200

    # 4. TOPLU RİSKLİ MÜŞTERİLER LİSTESİ (Sayfalamalı / Paging) -> admin + analyst
    @api_bp.route("/customers/risky", methods=["GET"])
    @require_auth
    def get_risky_customers():
        query_dto = RiskyCustomersQueryDTO(**_extract_query_dict("page", "limit"))
        response_dto = customer_service.get_risky_customers(
            page=query_dto.page, limit=query_dto.limit
        )
        return jsonify(response_dto.model_dump()), 200

    # 4B. TÜM MÜŞTERİLER LİSTESİ (Sayfalamalı + Risk Filtreli) -> admin + analyst
    @api_bp.route("/customers", methods=["GET"])
    @require_auth
    def get_all_customers():
        query_dto = CustomerListQueryDTO(
            **_extract_query_dict("page", "limit", "min_risk", "max_risk", "risk_level")
        )
        response_dto = customer_service.get_all_customers(
            page=query_dto.page,
            limit=query_dto.limit,
            min_risk=query_dto.min_risk,
            max_risk=query_dto.max_risk,
            risk_level=query_dto.risk_level,
        )
        return jsonify(response_dto.model_dump()), 200

    # 5. YENİ MÜŞTERİ EKLEME (ACID Transaction + İlk ML Tahmini) -> YALNIZCA admin
    @api_bp.route("/customers", methods=["POST"])
    @require_roles("admin")
    def create_customer():
        payload = _get_valid_json_body()
        # Pydantic DTO tüm alanları (tc_no, GG-AA-YYYY doğum tarihi, 18 yaş, whitespace) doğrular
        request_dto = CustomerCreateRequestDTO(**payload)
        response_dto = customer_service.create_customer(request_dto)
        return jsonify(response_dto.model_dump()), 201

    # 6. MÜŞTERİ GÜNCELLEME (ML yeniden çalışır + Cache siler) -> YALNIZCA admin
    @api_bp.route("/customers/<int:customer_id>", methods=["PUT"])
    @require_roles("admin")
    def update_customer(customer_id: int):
        payload = _get_valid_json_body()
        request_dto = CustomerUpdateRequestDTO(**payload)
        response_dto = customer_service.update_customer(customer_id, request_dto)
        return jsonify(response_dto.model_dump()), 200

    # 7. MÜŞTERİ SİLME (CASCADE siler + Cache temizler) -> YALNIZCA admin
    @api_bp.route("/customers/<int:customer_id>", methods=["DELETE"])
    @require_roles("admin")
    def delete_customer(customer_id: int):
        response_dto = customer_service.delete_customer(customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 8. CANLI CHURN SİMÜLASYONU (DB'ye kaydetmez) -> admin + analyst
    @api_bp.route("/predict", methods=["POST"])
    @require_auth
    def simulate_prediction():
        payload = _get_valid_json_body()
        request_dto = PredictSimulationRequestDTO(**payload)
        response_dto = churn_service.simulate_with_chart_data(request_dto)
        return jsonify(response_dto.model_dump()), 200

    # 9. TEKİL MÜŞTERİ İÇİN İSTEĞE BAĞLI YENİDEN SKORLAMA -> YALNIZCA admin
    @api_bp.route("/customers/<int:customer_id>/predict", methods=["POST"])
    @require_roles("admin")
    def rescore_customer(customer_id: int):
        response_dto = customer_service.rescore_customer(customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 10. TÜM MÜŞTERİLER İÇİN TOPLU YENİDEN SKORLAMA -> YALNIZCA admin
    @api_bp.route("/customers/predict-all", methods=["POST"])
    @require_roles("admin")
    def rescore_all_customers():
        response_dto = customer_service.rescore_all_customers()
        return jsonify(response_dto.model_dump()), 200

    return api_bp
