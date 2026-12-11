"""
==============================================================================
KİMLİK DOĞRULAMA SERVİSİ (src/services/auth_service.py)
==============================================================================
Kullanıcı adı ve şifre doğrulamasını (`werkzeug.security.check_password_hash`)
yapar, başarılıysa imzalı JWT token üretir. Güvenlik gereği kullanıcı bulunamazsa
da şifre yanlışsa da aynı genel hata mesajını döndürür (user enumeration önlenir).
==============================================================================
"""

from werkzeug.security import check_password_hash

from src.config.security_config import SECURITY_CONFIG
from src.dtos.auth_dto import LoginRequestDTO, LoginResponseDTO, UserInfoDTO
from src.exceptions.exceptions import UnauthorizedError
from src.repositories.user_repository import UserRepository
from src.security.jwt_utils import create_access_token


class AuthService:
    """Giriş doğrulama ve JWT token üretim servisi."""

    def __init__(self, user_repository: UserRepository) -> None:
        self.user_repository = user_repository

    def login(self, dto: LoginRequestDTO) -> LoginResponseDTO:
        """Kullanıcı kimlik bilgilerini doğrular ve imzalı JWT Bearer token döner."""
        user_row = self.user_repository.get_by_username(dto.username)
        if user_row is None or not check_password_hash(
            user_row["password_hash"], dto.password
        ):
            # Güvenlik kuralı: Hangi alanın yanlış olduğunu (kullanıcı mı şifre mi) sızdırma
            raise UnauthorizedError("Kullanıcı adı veya şifre hatalı.")

        user_id = int(user_row["user_id"])
        username = str(user_row["username"])
        role = str(user_row["role"])

        token = create_access_token(user_id=user_id, username=username, role=role)

        return LoginResponseDTO(
            access_token=token,
            token_type="Bearer",
            expires_in_minutes=SECURITY_CONFIG["jwt_expiration_minutes"],
            user=UserInfoDTO(user_id=user_id, username=username, role=role),
        )
