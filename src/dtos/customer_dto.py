"""
==============================================================================
MÜŞTERİ CRUD DTO SINIFLARI (dtos/customer_dto.py)
==============================================================================
Java Spring Boot'taki Request/Response DTO + @Valid yapısının Python (Pydantic v2)
karşılığıdır. Müşteri oluşturma, güncelleme, silme ve tekil sorgulama şemalarını içerir.
==============================================================================
"""

from datetime import date
from typing import Any, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.dtos.prediction_dto import PredictionSummaryDTO
from src.validations.validators import (
    MAX_BALANCE,
    MAX_ESTIMATED_SALARY,
    TC_NO_PATTERN,
    normalize_and_validate_city,
    parse_turkish_or_iso_date,
    strip_literal_input,
    truncate_financial_amount,
    validate_person_name,
)


# ==============================================================================
# 1. REQUEST (GİRDİ) DTO SINIFLARI
# ==============================================================================

class CustomerCreateRequestDTO(BaseModel):
    """POST /api/customers -> Yeni müşteri kaydı oluştururken gelen JSON şeması."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    tc_no: str = Field(..., description="11 haneli, 0 ile başlamayan T.C. Kimlik Numarası")
    first_name: str = Field(..., description="Müşteri Adı")
    last_name: str = Field(..., description="Müşteri Soyadı")
    gender: Literal["Male", "Female"] = Field(..., description="Cinsiyet ('Male' veya 'Female')")
    date_of_birth: date = Field(..., description="Doğum Tarihi (GG-AA-YYYY veya GG.AA.YYYY formatında)")
    city: str = Field(..., description="Yaşadığı Şehir (Örn: İstanbul, Ankara, İzmir, Bursa)")

    # Yeni müşterinin KKB/Findeks puanı gelmezse varsayılan 600, çalışma yılı gelmezse 0 atanır
    credit_score: int = Field(default=600, ge=300, le=850, description="Kredi Skoru (300 - 850 arası, varsayılan: 600)")
    balance: float = Field(default=0.0, ge=0.0, le=MAX_BALANCE, description="Hesap Bakiyesi (0 - 100.000.000 TL)")
    tenure: int = Field(default=0, ge=0, le=50, description="Bankayla çalıştığı yıl sayısı (varsayılan: 0)")
    num_of_products: int = Field(default=1, ge=1, le=10, description="Kullandığı banka ürün adedi (En az 1)")
    has_credit_card: bool = Field(default=False, description="Kredi kartı var mı? (true / false)")
    is_active_member: bool = Field(default=True, description="Aktif hesap kullanıcısı mı? (true / false)")
    estimated_salary: float = Field(..., ge=0.0, le=MAX_ESTIMATED_SALARY, description="Tahmini yıllık maaş (0 - 50.000.000 TL)")

    @field_validator("tc_no")
    @classmethod
    def validate_tc_no(cls, value: str) -> str:
        """T.C. Kimlik Numarasının sadece 0-9 ASCII rakamlarından oluşan 11 hane olduğunu ve 0 ile başlamadığını doğrular."""
        cleaned = value.strip()
        if not TC_NO_PATTERN.match(cleaned):
            raise ValueError("T.C. Kimlik Numarası tam 11 haneli olmalı, sadece 0-9 rakamı içermeli ve 0 ile başlamamalıdır.")
        return cleaned

    @field_validator("first_name")
    @classmethod
    def validate_first_name(cls, value: str) -> str:
        return validate_person_name(value, "Ad")

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, value: str) -> str:
        return validate_person_name(value, "Soyad")

    @field_validator("gender", mode="before")
    @classmethod
    def clean_gender(cls, value: Any) -> Any:
        return strip_literal_input(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return normalize_and_validate_city(value)

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def parse_dob(cls, value: Any) -> date:
        """Pydantic'in varsayılan kontrolünden önce Gün-Ay-Yıl formatını ayrıştırır."""
        return parse_turkish_or_iso_date(value)

    @field_validator("date_of_birth")
    @classmethod
    def validate_adult_age(cls, dob: date) -> date:
        """Bankacılık kuralı: Müşterinin doğum tarihi en az 18 yıl öncesinden başlamalıdır (18-100 yaş)."""
        today = date.today()
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        if age < 18 or age > 100:
            raise ValueError(f"Müşteri yaşı 18 ile 100 arasında olmalıdır (Hesaplanan yaş: {age}).")
        return dob

    @field_validator("balance", "estimated_salary")
    @classmethod
    def truncate_money_fields(cls, value: float) -> float:
        """init_database.py ile tutarlılık için bakiye ve maaş küsuratlarını yuvarlamadan keser."""
        return truncate_financial_amount(value)


class CustomerUpdateRequestDTO(BaseModel):
    """PUT /api/customers/<id> -> Mevcut müşterinin finansal/hesap bilgilerini güncelleme şeması."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    city: Optional[str] = Field(default=None, description="Yeni şehir bilgisi")
    credit_score: Optional[int] = Field(default=None, ge=300, le=850, description="Güncel kredi skoru (300 - 850)")
    balance: Optional[float] = Field(default=None, ge=0.0, le=MAX_BALANCE, description="Güncel hesap bakiyesi (0 - 100.000.000 TL)")
    tenure: Optional[int] = Field(default=None, ge=0, le=50, description="Güncel çalışma yılı")
    num_of_products: Optional[int] = Field(default=None, ge=1, le=10, description="Güncel ürün sayısı")
    has_credit_card: Optional[bool] = Field(default=None, description="Kredi kartı durumu")
    is_active_member: Optional[bool] = Field(default=None, description="Aktiflik durumu")
    estimated_salary: Optional[float] = Field(default=None, ge=0.0, le=MAX_ESTIMATED_SALARY, description="Güncel yıllık maaş (0 - 50.000.000 TL)")

    @field_validator("city")
    @classmethod
    def validate_optional_city(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return normalize_and_validate_city(value)

    @field_validator("balance", "estimated_salary")
    @classmethod
    def truncate_optional_money_fields(cls, value: Optional[float]) -> Optional[float]:
        """Güncellenen bakiye ve maaş küsuratlarını yuvarlamadan 2 basamağa keser."""
        if value is None:
            return None
        return truncate_financial_amount(value)

    @model_validator(mode="after")
    def validate_update_fields(self):
        """
        1. Tamamen boş bir JSON ({}) gönderilmesini engeller.
        2. Herhangi bir alanın açıkça 'null' olarak gönderilmesini ({"balance": null}) yasaklar.
        """
        if not self.model_fields_set:
            raise ValueError("Güncelleme için en az bir alan (bakiye, kredi skoru, aktiflik durumu vb.) gönderilmelidir.")

        null_fields = [
            field_name for field_name in self.model_fields_set
            if getattr(self, field_name) is None
        ]
        if null_fields:
            joined = ", ".join(f"'{f}'" for f in sorted(null_fields))
            raise ValueError(f"{joined} alanları 'null' olarak gönderilemez; geçerli değerler girmelisiniz.")
        return self


class RiskyCustomersQueryDTO(BaseModel):
    """GET /api/customers/risky -> Query parametrelerini toplu doğrulayan DTO."""
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, description="Sayfa numarası (en az 1)")
    limit: int = Field(default=50, ge=1, le=100, description="Sayfa başına kayıt sayısı (1 - 100)")


class CustomerListQueryDTO(BaseModel):
    """GET /api/customers -> Sayfalama, risk seviyesi ve risk aralığı parametrelerini toplu doğrulayan DTO."""
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, description="Sayfa numarası (en az 1)")
    limit: int = Field(default=50, ge=1, le=100, description="Sayfa başına kayıt sayısı (1 - 100)")
    min_risk: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Minimum risk (0.0 - 1.0)")
    max_risk: Optional[float] = Field(default=None, ge=0.0, le=1.0, description="Maksimum risk (0.0 - 1.0)")
    risk_level: Optional[Literal["low", "medium", "high"]] = Field(
        default=None,
        description="Opsiyonel risk seviyesi filtresi ('low', 'medium', 'high')",
    )

    @field_validator("risk_level", mode="before")
    @classmethod
    def normalize_risk_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned if cleaned else None
        return value

    @model_validator(mode="after")
    def validate_risk_bounds(self):
        """min_risk değerinin max_risk değerini aşmamasını sağlar."""
        if self.min_risk is not None and self.max_risk is not None and self.min_risk > self.max_risk:
            raise ValueError("Minimum risk değeri maksimum risk değerinden büyük olamaz.")
        return self


# ==============================================================================
# 2. RESPONSE (ÇIKTI) DTO SINIFLARI
# ==============================================================================

class CustomerResponseDTO(BaseModel):
    """Tekil müşteri sorgulama cevabı (Müşteri + Hesap + En Son Tahmin + Cache Kaynağı)."""
    customer_id: int
    tc_no: str
    first_name: str
    last_name: str
    gender: str
    date_of_birth: str
    age: int
    city: str
    credit_score: int
    balance: float
    tenure: int
    num_of_products: int
    has_credit_card: bool
    is_active_member: bool
    estimated_salary: float
    is_churned: bool
    latest_prediction: Optional[PredictionSummaryDTO] = None
    data_source: str = "PostgreSQL"         # Frontend/Postman'de 'Redis Cache' mi yoksa 'PostgreSQL' mi olduğunu gösterir


class CustomerCreateResponseDTO(BaseModel):
    """POST /api/customers -> Başarılı müşteri oluşturma cevabı."""
    message: str
    customer: CustomerResponseDTO


class CustomerUpdateResponseDTO(BaseModel):
    """PUT /api/customers/<id> -> Başarılı güncelleme ve yeniden hesaplanan churn cevabı."""
    message: str
    customer: CustomerResponseDTO


class CustomerDeleteResponseDTO(BaseModel):
    """DELETE /api/customers/<id> -> Başarılı silme cevabı."""
    message: str
    deleted_customer_id: int
    tc_no: str


class CustomerListItemDTO(BaseModel):
    """Tüm müşteriler listesinde her satırda dönecek özet müşteri ve son tahmin bilgisi."""
    customer_id: int
    tc_no: str
    full_name: str
    gender: str
    city: str
    age: int
    balance: float
    credit_score: int
    num_of_products: int
    is_active_member: bool
    predicted_churn: Optional[bool] = None
    churn_probability: Optional[float] = None
    risk_percentage: Optional[float] = None
    prediction_date: Optional[str] = None


class PaginatedCustomersResponseDTO(BaseModel):
    """GET /api/customers -> Sayfalanmış (Paging) tüm müşteriler listesi cevabı."""
    page: int                               # Bulunulan sayfa numarası
    limit: int                              # Sayfa başına kayıt sayısı (Varsayılan: 50)
    total_count: int                        # Veritabanındaki toplam müşteri sayısı
    total_pages: int                        # Toplam sayfa sayısı
    items: List[CustomerListItemDTO]        # O sayfadaki müşteriler
