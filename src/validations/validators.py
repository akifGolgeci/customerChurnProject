"""
==============================================================================
ORTAK DTO DOĞRULAMA YARDIMCILARI (validations/validators.py)
==============================================================================
DTO ve Controller katmanlarında ortak kullanılan regex desenleri, şehir
normalizasyonu ve alan doğrulama/dönüştürme yardımcı fonksiyonlarını içerir.
==============================================================================
"""

from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
import re
from typing import Any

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

# PostgreSQL NUMERIC(12, 2) kapasitesi (~10 milyar TL) içinde kalan gerçekçi bankacılık üst sınırları
MAX_BALANCE = 100_000_000.0          # 100 Milyon TL
MAX_ESTIMATED_SALARY = 50_000_000.0  # 50 Milyon TL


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
