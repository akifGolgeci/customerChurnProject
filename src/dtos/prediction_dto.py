"""
==============================================================================
TAHMİN VE SİMÜLASYON DTO SINIFLARI (dtos/prediction_dto.py)
==============================================================================
Canlı churn simülasyonu (What-If), tahmin özeti, geçmiş tahmin zaman çizelgesi
ve sayfalanmış riskli müşteri listesi şemalarını içerir.
==============================================================================
"""

from typing import Any, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.validations.validators import (
    MAX_BALANCE,
    MAX_ESTIMATED_SALARY,
    normalize_and_validate_city,
    strip_literal_input,
    truncate_financial_amount,
)


# ==============================================================================
# 1. REQUEST (GİRDİ) DTO SINIFLARI
# ==============================================================================

class PredictSimulationRequestDTO(BaseModel):
    """POST /api/predict -> Veritabanına kaydetmeden anlık churn simülasyonu (What-If) şeması."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    gender: Literal["Male", "Female"] = Field(..., description="Cinsiyet ('Male' veya 'Female')")
    city: str = Field(..., description="Şehir (Örn: İstanbul, Ankara, İzmir, Bursa)")
    age: int = Field(..., ge=18, le=100, description="Müşteri Yaşı (18 - 100)")
    credit_score: int = Field(..., ge=300, le=850, description="Kredi Skoru (300 - 850)")
    balance: float = Field(..., ge=0.0, le=MAX_BALANCE, description="Hesap Bakiyesi (0 - 100.000.000 TL)")
    tenure: int = Field(..., ge=0, le=50, description="Çalışma Yılı (0 - 50)")
    num_of_products: int = Field(..., ge=1, le=10, description="Ürün Sayısı (1 - 10)")
    is_active_member: bool = Field(..., description="Aktif Hesap Kullanıcısı mı?")
    estimated_salary: float = Field(..., ge=0.0, le=MAX_ESTIMATED_SALARY, description="Tahmini Yıllık Maaş (0 - 50.000.000 TL)")

    @field_validator("gender", mode="before")
    @classmethod
    def clean_sim_gender(cls, value: Any) -> Any:
        return strip_literal_input(value)

    @field_validator("city")
    @classmethod
    def validate_sim_city(cls, value: str) -> str:
        return normalize_and_validate_city(value)

    @field_validator("balance", "estimated_salary")
    @classmethod
    def truncate_sim_money_fields(cls, value: float) -> float:
        """Simülasyon ekranındaki bakiye ve maaş küsuratlarını yuvarlamadan keser."""
        return truncate_financial_amount(value)


# ==============================================================================
# 2. RESPONSE (ÇIKTI) DTO SINIFLARI
# ==============================================================================

class PredictionSummaryDTO(BaseModel):
    """Tahmin sonucunun standartlaştırılmış özet yapısı."""
    predicted_churn: bool                   # True = Terk Riski Var, False = Güvenli
    churn_probability: float                # 0.0000 - 1.0000 arası ham olasılık
    risk_percentage: float                  # 0.0 - 100.0 arası yüzdelik gösterim
    risk_level: str                         # "Düşük Risk", "Orta Risk" veya "Yüksek Risk"
    model_version: str                      # Tahmini üreten modelin versiyonu
    prediction_date: Optional[str] = None   # Tahminin üretildiği tarih/saat


class RiskFactorDTO(BaseModel):
    """Simülasyon ekranında grafik çizdirmek için her bir risk faktörünün durumu."""
    factor: str                             # Faktör adı (Örn: "Ürün Sayısı", "Aktiflik Durumu")
    value: str                              # Müşterinin değeri (Örn: "3 Ürün", "Pasif")
    impact_score: float                     # Modeldeki önem ağırlığı (%)
    status: str                             # "Risk Artırıcı" veya "Güvenli"


class PredictSimulationResponseDTO(BaseModel):
    """POST /api/predict -> Canlı simülasyon ve grafik görselleştirme cevabı."""
    predicted_churn: bool
    churn_probability: float
    risk_percentage: float
    threshold_used: float                   # Modelin karar sınırı (optimal_threshold.joblib üzerinden dinamik okunur)
    risk_level: str                         # "Düşük Risk", "Orta Risk" veya "Yüksek Risk"
    recommendation: str                     # Banka çalışanı için aksiyon önerisi
    risk_factors: List[RiskFactorDTO]       # Frontend'de çubuk grafik çizmek için faktör listesi


class PredictionHistoryQueryDTO(BaseModel):
    """GET /api/customers/<id>/history -> Tarihçe sayfalama parametrelerini doğrulayan DTO."""
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, description="Sayfa numarası (en az 1)")
    limit: int = Field(default=10, ge=1, le=100, description="Sayfa başına kayıt sayısı (1 - 100)")


class PredictionHistoryItemDTO(BaseModel):
    """Müşterinin geçmiş tahmin listesindeki tek bir zaman satırı."""
    prediction_id: int
    predicted_churn: bool
    churn_probability: float
    risk_percentage: float
    model_version: str
    prediction_date: str


class PredictionHistoryResponseDTO(BaseModel):
    """GET /api/customers/<id>/history -> Müşterinin sayfalanmış geçmiş tahmin zaman çizelgesi."""
    customer_id: int
    tc_no: str
    full_name: str
    page: int = 1
    limit: int = 10
    total_records: int
    total_pages: int = 1
    history: List[PredictionHistoryItemDTO]


class RiskyCustomerItemDTO(BaseModel):
    """Toplu riskli müşteri listesinde her satırda dönecek özet bilgi."""
    customer_id: int
    tc_no: str
    full_name: str
    city: str
    age: int
    balance: float
    credit_score: int
    num_of_products: int
    is_active_member: bool
    churn_probability: float
    risk_percentage: float
    prediction_date: str


class PaginatedRiskyCustomersResponseDTO(BaseModel):
    """GET /api/customers/risky -> Sayfalanmış (Paging) riskli müşteri listesi cevabı."""
    page: int                               # Bulunulan sayfa numarası
    limit: int                              # Sayfa başına kayıt sayısı (Varsayılan: 50)
    total_count: int                        # Veritabanındaki toplam riskli müşteri sayısı
    total_pages: int                        # Toplam sayfa sayısı
    items: List[RiskyCustomerItemDTO]       # O sayfadaki müşteriler


class BatchPredictionResponseDTO(BaseModel):
    """POST /api/customers/predict-all -> Tüm müşteriler için toplu yeniden skorlama cevabı."""
    message: str
    total_scored: int                       # Yeniden skorlanan toplam müşteri sayısı
    risky_count: int                        # Eşik değerinin üzerinde çıkan riskli müşteri sayısı
    model_version: str                      # Skorlamayı yapan modelin versiyonu
    duration_seconds: float                 # Toplam işlem süresi (saniye)
