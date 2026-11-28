"""
==============================================================================
VERİ TRANSFER NESNELERİ - DTO KATMANI (dtos/customer_dto.py)
==============================================================================
Java Spring Boot'taki Request/Response DTO + @Valid yapısının Python (Pydantic v2)
karşılığıdır. İstemciden (Postman / Frontend) gelen her veriyi daha servis katmanına
inmeden tip, format ve iş kuralı açısından denetler. Hatalıysa ValidationError fırlatır.
==============================================================================
"""

from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
import re
from typing import Any, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Türkçe harfler ve sadece normal boşluk içeren isim/şehir doğrulama deseni (\n ve \t engellenir)
TURKISH_ALPHA_PATTERN = re.compile(r"^[a-zA-ZçğıöşüÇĞİÖŞÜ ]+$")
# 11 haneli, 0 ile başlamayan ve sadece ASCII 0-9 rakamlarından oluşan T.C. No deseni
TC_NO_PATTERN = re.compile(r"^[1-9][0-9]{10}$")

# Modelin eğitildiği ana şehirler için büyük/küçük harf duyarsız normalizasyon sözlüğü
KNOWN_CITIES_MAP = {
    "istanbul": "İstanbul",
    "ankara": "Ankara",
    "izmir": "İzmir",
}


# ==============================================================================
# ORTAK DOĞRULAMA YARDIMCI FONKSİYONLARI (Kod tekrarını önler)
# ==============================================================================

def normalize_and_validate_city(value: str) -> str:
    """Şehir bilgisinin sadece harflerden oluştuğunu doğrular ve bilinen şehirleri standartlaştırır."""
    # Önce regex ile \n ve \t engellenir, sonra ortadaki çoklu boşluklar tek boşluğa indirilir
    stripped = value.strip()
    if not TURKISH_ALPHA_PATTERN.match(stripped):
        raise ValueError("Şehir adı sadece harflerden ve tek boşluktan oluşmalıdır.")
    cleaned = " ".join(stripped.split())
    if len(cleaned) < 2 or len(cleaned) > 50:
        raise ValueError("Şehir adı 2-50 karakter arasında olmalıdır.")

    # Türkçe 'İ/I' dönüşüm hatalarını ve Unicode birleştirme noktasını (\u0307) temizliyoruz
    lower_key = cleaned.replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")
    if lower_key in KNOWN_CITIES_MAP:
        return KNOWN_CITIES_MAP[lower_key]
    # Yeni şehirler (Bursa, Antalya vb.) için baş harfi büyütülmüş temiz halini döndürür
    return cleaned.title()


def validate_person_name(value: str, field_name: str) -> str:
    """Ad ve Soyad alanlarının rakam, \n, \t veya sadece boşluk içermediğini doğrular."""
    stripped = value.strip()
    if not TURKISH_ALPHA_PATTERN.match(stripped):
        raise ValueError(f"{field_name} sadece harflerden oluşmalı, rakam veya özel karakter içermemelidir.")
    cleaned = " ".join(stripped.split())
    if len(cleaned) < 2 or len(cleaned) > 50:
        raise ValueError(f"{field_name} en az 2, en fazla 50 karakter olmalıdır.")
    return cleaned.title()


def parse_turkish_or_iso_date(value: Any) -> date:
    """
    Doğum tarihini Gün-Ay-Yıl (GG-AA-YYYY, GG.AA.YYYY, GG/AA/YYYY) veya
    ISO (YYYY-AA-GG) formatlarından okuyup Python date nesnesine çevirir.
    """
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        for fmt in ("%d-%m-%Y", "%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
    raise ValueError("Doğum tarihi 'GG-AA-YYYY' (örn: 20-05-1995) veya 'GG.AA.YYYY' formatında olmalıdır.")


def truncate_financial_amount(value: float) -> float:
    """
    Para değerlerini yuvarlama (round) yapmadan virgülden sonra 2 basamağa keser (truncation).
    IEEE-754 kayan nokta hatalarını (örn: 19.99 * 100 = 1998.9999) önlemek için Decimal kullanır.
    """
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def strip_literal_input(value: Any) -> Any:
    """Pydantic Literal alanlarında str_strip_whitespace öncesi kenar boşluklarını temizler."""
    return value.strip() if isinstance(value, str) else value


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
    balance: float = Field(default=0.0, ge=0.0, description="Hesap Bakiyesi (0 veya pozitif)")
    tenure: int = Field(default=0, ge=0, le=50, description="Bankayla çalıştığı yıl sayısı (varsayılan: 0)")
    num_of_products: int = Field(default=1, ge=1, le=10, description="Kullandığı banka ürün adedi (En az 1)")
    has_credit_card: bool = Field(default=False, description="Kredi kartı var mı? (true / false)")
    is_active_member: bool = Field(default=True, description="Aktif hesap kullanıcısı mı? (true / false)")
    estimated_salary: float = Field(..., ge=0.0, description="Tahmini yıllık maaş (0 veya pozitif)")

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
        return validate_person_name(value, "Ad (first_name)")

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, value: str) -> str:
        return validate_person_name(value, "Soyad (last_name)")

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
    balance: Optional[float] = Field(default=None, ge=0.0, description="Güncel hesap bakiyesi")
    tenure: Optional[int] = Field(default=None, ge=0, le=50, description="Güncel çalışma yılı")
    num_of_products: Optional[int] = Field(default=None, ge=1, le=10, description="Güncel ürün sayısı")
    has_credit_card: Optional[bool] = Field(default=None, description="Kredi kartı durumu")
    is_active_member: Optional[bool] = Field(default=None, description="Aktiflik durumu")
    estimated_salary: Optional[float] = Field(default=None, ge=0.0, description="Güncel tahmini maaş")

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
            raise ValueError("Güncelleme için en az bir alan (balance, credit_score, is_active_member vb.) gönderilmelidir.")

        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"'{field_name}' alanı 'null' olarak gönderilemez; geçerli bir değer girmelisiniz.")
        return self


class PredictSimulationRequestDTO(BaseModel):
    """POST /api/predict -> Veritabanına kaydetmeden anlık churn simülasyonu (What-If) şeması."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    gender: Literal["Male", "Female"] = Field(..., description="Cinsiyet ('Male' veya 'Female')")
    city: str = Field(..., description="Şehir (Örn: İstanbul, Ankara, İzmir, Bursa)")
    age: int = Field(..., ge=18, le=100, description="Müşteri Yaşı (18 - 100)")
    credit_score: int = Field(..., ge=300, le=850, description="Kredi Skoru (300 - 850)")
    balance: float = Field(..., ge=0.0, description="Hesap Bakiyesi")
    tenure: int = Field(..., ge=0, le=50, description="Çalışma Yılı (0 - 50)")
    num_of_products: int = Field(..., ge=1, le=10, description="Ürün Sayısı (1 - 10)")
    is_active_member: bool = Field(..., description="Aktif Hesap Kullanıcısı mı?")
    estimated_salary: float = Field(..., ge=0.0, description="Tahmini Yıllık Maaş")

    @field_validator("gender", mode="before")
    @classmethod
    def clean_sim_gender(cls, value: Any) -> Any:
        return strip_literal_input(value)

    @field_validator("city")
    @classmethod
    def validate_sim_city(cls, value: str) -> str:
        return normalize_and_validate_city(value)


# ==============================================================================
# 2. RESPONSE (ÇIKTI) DTO SINIFLARI
# ==============================================================================

class PredictionSummaryDTO(BaseModel):
    """Tahmin sonucunun standartlaştırılmış özet yapısı."""
    predicted_churn: bool                   # True = Terk Riski Var, False = Güvenli
    churn_probability: float           # 0.0000 - 1.0000 arası ham olasılık
    risk_percentage: float             # 0.0 - 100.0 arası yüzdelik gösterim
    risk_level: str                         # "Düşük Risk", "Orta Risk" veya "Yüksek Risk"
    model_version: str                      # Tahmini üreten modelin versiyonu
    prediction_date: Optional[str] = None   # Tahminin üretildiği tarih/saat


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


class RiskFactorDTO(BaseModel):
    """Simülasyon ekranında grafik çizdirmek için her bir risk faktörünün durumu."""
    factor: str                             # Faktör adı (Örn: "Ürün Sayısı", "Aktiflik Durumu")
    value: str                              # Müşterinin değeri (Örn: "3 Ürün", "Pasif")
    impact_score: float                # Modeldeki önem ağırlığı (%)
    status: str                             # "Risk Artırıcı" veya "Güvenli"


class PredictSimulationResponseDTO(BaseModel):
    """POST /api/predict -> Canlı simülasyon ve grafik görselleştirme cevabı."""
    predicted_churn: bool
    churn_probability: float
    risk_percentage: float
    threshold_used: float                   # Modelin karar sınırı (0.5816 -> %58.16)
    risk_level: str                         # "Düşük Risk", "Orta Risk" veya "Yüksek Risk"
    recommendation: str                     # Banka çalışanı için aksiyon önerisi
    risk_factors: List[RiskFactorDTO]       # Frontend'de çubuk grafik çizmek için faktör listesi


class PredictionHistoryItemDTO(BaseModel):
    """Müşterinin geçmiş tahmin listesindeki tek bir zaman satırı."""
    prediction_id: int
    predicted_churn: bool
    churn_probability: float
    risk_percentage: float
    model_version: str
    prediction_date: str


class PredictionHistoryResponseDTO(BaseModel):
    """GET /api/customers/<id>/history -> Müşterinin tüm geçmiş tahmin zaman çizelgesi."""
    customer_id: int
    tc_no: str
    full_name: str
    total_records: int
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
