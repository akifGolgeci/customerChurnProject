"""
==============================================================================
KİMLİK DOĞRULAMA DTO SINIFLARI (src/dtos/auth_dto.py)
==============================================================================
`POST /api/auth/login`, `POST /api/auth/refresh` ve `POST /api/auth/logout`
istek/yanıt sözleşmelerini standartlaştıran Pydantic v2 şemalarıdır.
==============================================================================
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LoginRequestDTO(BaseModel):
    """POST /api/auth/login -> Kullanıcı adı ve şifre giriş şeması."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    username: str = Field(..., min_length=2, max_length=50, description="Kullanıcı adı")
    password: str = Field(..., min_length=1, max_length=128, description="Kullanıcı şifresi")

    @field_validator("username")
    @classmethod
    def validate_username_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(ch in cleaned for ch in ("\n", "\r", "\t", " ")):
            raise ValueError("Kullanıcı adı boşluk veya satır sonu karakteri içeremez.")
        return cleaned.lower()


class RefreshTokenRequestDTO(BaseModel):
    """POST /api/auth/refresh ve POST /api/auth/logout -> Refresh Token şeması."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    refresh_token: str = Field(
        ...,
        min_length=20,
        max_length=512,
        description="Sunucu tarafından verilen yenileme belirteci (Refresh Token)",
    )

    @field_validator("refresh_token")
    @classmethod
    def validate_refresh_token_format(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(ch in cleaned for ch in ("\n", "\r", "\t", " ")):
            raise ValueError("Yenileme belirteci boşluk veya satır sonu karakteri içeremez.")
        return cleaned


class UserInfoDTO(BaseModel):
    """Token içindeki veya yanıttaki güvenli kullanıcı özeti (şifre hash'i içermez)."""

    user_id: int
    username: str
    role: str


class LoginResponseDTO(BaseModel):
    """Giriş veya token yenileme sonrası dönen Access + Refresh Token çifti."""

    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in_minutes: int
    refresh_expires_in_minutes: int
    user: UserInfoDTO


class LogoutResponseDTO(BaseModel):
    """POST /api/auth/logout -> Çıkış (token iptal) yanıtı."""

    message: str
    revoked: bool
