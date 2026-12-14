"""
==============================================================================
KİMLİK DOĞRULAMA SERVİSİ (src/services/auth_service.py)
==============================================================================
1. Login: Kullanıcı adı ve şifre doğrulamasını (`check_password_hash`) yapar;
   başarılıysa 15 dakikalık JWT Access Token ile PostgreSQL `refresh_tokens`
   tablosunda SHA-256 özeti saklanan 24 saatlik (1440 dk) Refresh Token üretir.
2. Refresh (Token Rotation + Reuse Detection): Gelen Refresh Token'ın özetini
   doğrular, eski token'ı iptal edip tek atomik işlemle yeni çift üretir. Daha
   önce iptal edilmiş bir token tekrar gelirse hırsızlık şüphesiyle kullanıcının
   tüm aktif oturumlarını sonlandırır.
3. Logout: Gönderilen Refresh Token'ı sunucu tarafında (`revoked = TRUE`) iptal
   eder.
==============================================================================
"""

from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash

from src.config.logger import get_logger
from src.config.security_config import SECURITY_CONFIG
from src.dtos.auth_dto import (
    LoginRequestDTO,
    LoginResponseDTO,
    LogoutResponseDTO,
    RefreshTokenRequestDTO,
    UserInfoDTO,
)
from src.exceptions.exceptions import UnauthorizedError
from src.repositories.refresh_token_repository import RefreshTokenRepository
from src.repositories.user_repository import UserRepository
from src.security.jwt_utils import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)

logger = get_logger(__name__)


class AuthService:
    """Giriş doğrulama, Access/Refresh Token üretimi, rotasyon ve çıkış servisi."""

    def __init__(
        self,
        user_repository: UserRepository,
        refresh_token_repository: RefreshTokenRepository,
    ) -> None:
        self.user_repository = user_repository
        self.refresh_token_repository = refresh_token_repository

    def _build_session_response(
        self,
        user_id: int,
        username: str,
        role: str,
        raw_refresh_token: str,
    ) -> LoginResponseDTO:
        access_token = create_access_token(
            user_id=user_id, username=username, role=role
        )
        return LoginResponseDTO(
            access_token=access_token,
            refresh_token=raw_refresh_token,
            token_type="Bearer",
            expires_in_minutes=SECURITY_CONFIG["jwt_expiration_minutes"],
            refresh_expires_in_minutes=SECURITY_CONFIG[
                "refresh_token_expiration_minutes"
            ],
            user=UserInfoDTO(user_id=user_id, username=username, role=role),
        )

    def login(self, dto: LoginRequestDTO) -> LoginResponseDTO:
        """Kullanıcı kimlik bilgilerini doğrular ve Access + Refresh Token çifti döner."""
        user_row = self.user_repository.get_by_username(dto.username)
        if user_row is None or not check_password_hash(
            user_row["password_hash"], dto.password
        ):
            # Güvenlik kuralı: Hangi alanın yanlış olduğunu (kullanıcı mı şifre mi) sızdırma
            raise UnauthorizedError("Kullanıcı adı veya şifre hatalı.")

        user_id = int(user_row["user_id"])
        username = str(user_row["username"])
        role = str(user_row["role"])

        raw_refresh, refresh_hash = generate_refresh_token()
        expires_at = datetime.now(timezone.utc) + timedelta(
            minutes=SECURITY_CONFIG["refresh_token_expiration_minutes"]
        )
        self.refresh_token_repository.create_token(
            user_id=user_id,
            token_hash=refresh_hash,
            expires_at=expires_at,
        )

        return self._build_session_response(user_id, username, role, raw_refresh)

    def refresh(self, dto: RefreshTokenRequestDTO) -> LoginResponseDTO:
        """
        Refresh Token ile yeni Access + Refresh Token çifti üretir (Token Rotation).
        Daha önce iptal edilmiş bir token gelirse Reuse Detection ile kullanıcının
        tüm aktif Refresh Token'larını iptal eder.
        """
        token_hash = hash_refresh_token(dto.refresh_token)
        token_row = self.refresh_token_repository.get_by_hash(token_hash)

        if token_row is None:
            raise UnauthorizedError(
                "Geçersiz veya süresi dolmuş yenileme belirteci (refresh token)."
            )

        user_id = int(token_row["user_id"])
        token_id = int(token_row["token_id"])

        # Reuse Detection: İptal edilmiş token'ın yeniden kullanım girişimi -> tüm oturumları kapat
        if token_row.get("revoked"):
            logger.warning(
                f"Refresh token reuse detected for user_id={user_id}; revoking all active tokens."
            )
            self.refresh_token_repository.revoke_all_for_user(user_id)
            raise UnauthorizedError(
                "Bu yenileme belirteci daha önce kullanılmış veya iptal edilmiş. "
                "Güvenlik nedeniyle tüm oturumlar sonlandırıldı."
            )

        expires_at = token_row["expires_at"]
        if isinstance(expires_at, datetime) and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        now = datetime.now(timezone.utc)
        if not isinstance(expires_at, datetime) or now >= expires_at:
            self.refresh_token_repository.revoke_by_hash(token_hash)
            raise UnauthorizedError(
                "Oturum yenileme süreniz doldu. Lütfen tekrar giriş yapın."
            )

        user_row = self.user_repository.get_by_id(user_id)
        if user_row is None:
            self.refresh_token_repository.revoke_by_hash(token_hash)
            raise UnauthorizedError("Kullanıcı hesabı bulunamadı veya erişime kapalı.")

        new_raw_refresh, new_refresh_hash = generate_refresh_token()
        new_expires_at = now + timedelta(
            minutes=SECURITY_CONFIG["refresh_token_expiration_minutes"]
        )
        rotated_id = self.refresh_token_repository.rotate_token(
            old_token_id=token_id,
            user_id=user_id,
            new_token_hash=new_refresh_hash,
            new_expires_at=new_expires_at,
        )
        if rotated_id is None:
            logger.warning(
                f"Concurrent refresh token rotation conflict for user_id={user_id}; revoking all active tokens."
            )
            self.refresh_token_repository.revoke_all_for_user(user_id)
            raise UnauthorizedError(
                "Yenileme belirteci eşzamanlı kullanım nedeniyle iptal edildi. "
                "Lütfen tekrar giriş yapın."
            )

        return self._build_session_response(
            user_id=int(user_row["user_id"]),
            username=str(user_row["username"]),
            role=str(user_row["role"]),
            raw_refresh_token=new_raw_refresh,
        )

    def logout(self, dto: RefreshTokenRequestDTO) -> LogoutResponseDTO:
        """Gönderilen Refresh Token'ı sunucu tarafında (`revoked = TRUE`) iptal eder."""
        token_hash = hash_refresh_token(dto.refresh_token)
        revoked = self.refresh_token_repository.revoke_by_hash(token_hash)
        return LogoutResponseDTO(
            message="Oturum güvenli şekilde sonlandırıldı.",
            revoked=revoked,
        )
