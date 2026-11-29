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
    CustomerUpdateRequestDTO,
)
from src.dtos.prediction_dto import PredictSimulationRequestDTO
from src.validations.validators import TC_NO_PATTERN
from src.exceptions.exceptions import BusinessValidationError
from src.repositories.customer_repository import CustomerRepository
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


def _parse_int_query_param(param_name: str, default: int) -> int:
    """
    Query parametresini güvenli tam sayıya çevirir.
    Flask'ın request.args.get(..., type=int) çağrısı '?page=abc' hatasını sessizce yutar;
    bu yardımcı fonksiyon hatalı tipte açıkça HTTP 400 döndürür.
    """
    raw = request.args.get(param_name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise BusinessValidationError(
            f"'{param_name}' parametresi geçerli bir tam sayı olmalıdır (Gönderilen: '{raw}')."
        )


def _parse_float_query_param(param_name: str, default: float) -> float:
    """Query parametresini güvenli ondalık sayıya (float) çevirir, geçersizse HTTP 400 fırlatır."""
    raw = request.args.get(param_name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError:
        raise BusinessValidationError(
            f"'{param_name}' parametresi geçerli bir ondalık sayı olmalıdır (Gönderilen: '{raw}')."
        )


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

        return jsonify({
            "status": status_label,
            "components": {
                "postgresql": "UP" if db_ok else "DOWN",
                "xgboost_model": "READY" if ml_ok else "NOT_LOADED",
                "redis_cache": "UP" if redis_ok else "DOWN (PostgreSQL Fallback Aktif)",
            },
        }), http_code

    # 2. TEKİL MÜŞTERİ SORGULAMA (T.C. No veya Müşteri ID ile)
    @api_bp.route("/customers/lookup", methods=["GET"])
    def lookup_customer():
        raw_tc = request.args.get("tc_no")
        raw_id = request.args.get("customer_id")

        tc_no = raw_tc.strip() if raw_tc and raw_tc.strip() != "" else None
        id_str = raw_id.strip() if raw_id and raw_id.strip() != "" else None

        if tc_no and id_str:
            raise BusinessValidationError(
                "Lütfen 'tc_no' veya 'customer_id' parametrelerinden yalnızca birini gönderin."
            )

        if tc_no is not None and not TC_NO_PATTERN.match(tc_no):
            raise BusinessValidationError(
                "T.C. Kimlik Numarası tam 11 haneli olmalı, sadece 0-9 rakamı içermeli ve 0 ile başlamamalıdır."
            )

        customer_id = None
        if id_str is not None:
            if not id_str.isdigit() or int(id_str) < 1:
                raise BusinessValidationError("'customer_id' parametresi pozitif bir tam sayı olmalıdır.")
            customer_id = int(id_str)

        response_dto = customer_service.lookup_customer(tc_no=tc_no, customer_id=customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 3. MÜŞTERİNİN GEÇMİŞ TAHMİN TARİHÇESİ (Timeline)
    @api_bp.route("/customers/<int:customer_id>/history", methods=["GET"])
    def get_customer_history(customer_id: int):
        response_dto = customer_service.get_prediction_history(customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 4. TOPLU RİSKLİ MÜŞTERİLER LİSTESİ (Sayfalamalı / Paging - Varsayılan: 50 kayıt)
    @api_bp.route("/customers/risky", methods=["GET"])
    def get_risky_customers():
        page = _parse_int_query_param("page", default=1)
        limit = _parse_int_query_param("limit", default=50)
        min_prob = _parse_float_query_param("min_prob", default=0.0)

        response_dto = customer_service.get_risky_customers(
            page=page, limit=limit, min_prob=min_prob
        )
        return jsonify(response_dto.model_dump()), 200

    # 4B. TÜM MÜŞTERİLER LİSTESİ (Sayfalamalı / Paging - Varsayılan: 50 kayıt)
    @api_bp.route("/customers", methods=["GET"])
    def get_all_customers():
        page = _parse_int_query_param("page", default=1)
        limit = _parse_int_query_param("limit", default=50)

        response_dto = customer_service.get_all_customers(page=page, limit=limit)
        return jsonify(response_dto.model_dump()), 200

    # 5. YENİ MÜŞTERİ EKLEME (3 Tabloya ACID Transaction + İlk ML Tahmini)
    @api_bp.route("/customers", methods=["POST"])
    def create_customer():
        payload = _get_valid_json_body()
        # Pydantic DTO tüm alanları (tc_no, GG-AA-YYYY doğum tarihi, 18 yaş, whitespace) doğrular
        request_dto = CustomerCreateRequestDTO(**payload)
        response_dto = customer_service.create_customer(request_dto)
        return jsonify(response_dto.model_dump()), 201

    # 6. MÜŞTERİ GÜNCELLEME (Sadece o müşteri için ML çalışır, tarihçeye yeni satır ekler, Cache siler)
    @api_bp.route("/customers/<int:customer_id>", methods=["PUT"])
    def update_customer(customer_id: int):
        payload = _get_valid_json_body()
        request_dto = CustomerUpdateRequestDTO(**payload)
        response_dto = customer_service.update_customer(customer_id, request_dto)
        return jsonify(response_dto.model_dump()), 200

    # 7. MÜŞTERİ SİLME (CASCADE ile hesap/tahmin siler + Cache temizler)
    @api_bp.route("/customers/<int:customer_id>", methods=["DELETE"])
    def delete_customer(customer_id: int):
        response_dto = customer_service.delete_customer(customer_id)
        return jsonify(response_dto.model_dump()), 200

    # 8. CANLI CHURN SİMÜLASYONU (DB'ye kaydetmez, Grafik için Risk Faktörleri döner)
    @api_bp.route("/predict", methods=["POST"])
    def simulate_prediction():
        payload = _get_valid_json_body()
        request_dto = PredictSimulationRequestDTO(**payload)
        response_dto = churn_service.simulate_with_chart_data(request_dto)
        return jsonify(response_dto.model_dump()), 200

    return api_bp
