"""
==============================================================================
KİMLİK DOĞRULAMA CONTROLLER'I (src/controllers/auth_controller.py)
==============================================================================
JWT girişi (`/api/auth/login`) ve aktif oturum bilgisi (`/api/auth/me`)
uç noktalarını yönetir. Login endpoint'i brute-force saldırılarına karşı
Rate Limiter (dakikada 10 deneme) ile korunur.
==============================================================================
"""

from flask import Blueprint, g, jsonify
from flask_limiter import Limiter

from src.controllers.customer_controller import _get_valid_json_body
from src.dtos.auth_dto import LoginRequestDTO, UserInfoDTO
from src.security.decorators import require_auth
from src.services.auth_service import AuthService


def create_auth_blueprint(auth_service: AuthService, limiter: Limiter) -> Blueprint:
    """Auth Blueprint'ini oluşturur ve login için rate limit bağlar."""
    auth_bp = Blueprint("auth_api", __name__, url_prefix="/api/auth")

    @auth_bp.route("/login", methods=["POST"])
    @limiter.limit("10 per minute")
    def login():
        payload = _get_valid_json_body()
        request_dto = LoginRequestDTO(**payload)
        response_dto = auth_service.login(request_dto)
        return jsonify(response_dto.model_dump()), 200

    @auth_bp.route("/me", methods=["GET"])
    @require_auth
    def get_current_user():
        user_dto = UserInfoDTO(**g.current_user)
        return jsonify(user_dto.model_dump()), 200

    return auth_bp
