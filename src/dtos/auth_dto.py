"""
==============================================================================
KİMLİK DOĞRULAMA DTO SINIFLARI (src/dtos/auth_dto.py)
==============================================================================
`POST /api/auth/login` giriş isteğini ve `LoginResponseDTO` JWT oturum
yanıtını standartlaştıran Pydantic v2 şemalarıdır.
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


class UserInfoDTO(BaseModel):
    """Token içindeki veya yanıttaki güvenli kullanıcı özeti (şifre hash'i içermez)."""

    user_id: int
    username: str
    role: str


class LoginResponseDTO(BaseModel):
    """Başarılı giriş sonrası dönen JWT Bearer Token ve kullanıcı bilgisi."""

    access_token: str
    token_type: str = "Bearer"
    expires_in_minutes: int
    user: UserInfoDTO
