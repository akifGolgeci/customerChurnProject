"""
==============================================================================
SUNUM VE BİÇİMLENDİRME YARDIMCILARI (src/frontend/formatters.py)
==============================================================================
Veritabanı ve ML modeli dil-bağımsız standart değerler ("Male"/"Female",
ISO tarih YYYY-AA-GG, ABD ondalık noktası) tutar. Kullanıcıya gösterim
(Türkçe tarih GG.AA.YYYY, Türkçe para formatı 95.000,00 TL, %68,19) yalnızca
arayüz katmanında ve tek merkezden yapılır.

Böylece hem kod tekrarını (DRY) önleriz hem de API kontratını bozmayız.
==============================================================================
"""

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import streamlit as st

# PostgreSQL Docker konteyneri zaman damgalarını UTC kaydeder; Türkiye sabit UTC+3'tür.
TR_TIMEZONE = timezone(timedelta(hours=3))

# Backend DTO ve PostgreSQL NUMERIC(12, 2) ile uyumlu gerçekçi bankacılık üst sınırları
MAX_BALANCE = 100_000_000.0
MAX_ESTIMATED_SALARY = 50_000_000.0

# Veritabanı/ML değeri -> Ekranda görünecek Türkçe karşılık
GENDER_TO_TR: Dict[str, str] = {
    "Male": "Erkek",
    "Female": "Kadın",
}

# Formlardan API'ye gönderirken Türkçe -> Backend/ML karşılığı
TR_TO_GENDER: Dict[str, str] = {
    "Erkek": "Male",
    "Kadın": "Female",
}


def _is_missing(value: Any) -> bool:
    """None veya pandas NaN değerlerini tek yerden güvenli kontrol eder."""
    return value is None or (isinstance(value, float) and math.isnan(value))


def format_gender(value: Optional[str]) -> str:
    """Backend'den gelen cinsiyet kodunu Türkçe etikete çevirir."""
    if not value:
        return "-"
    return GENDER_TO_TR.get(value, value)


def format_bool_tr(value: bool) -> str:
    """True/False değerlerini kullanıcı dostu Evet/Hayır metnine çevirir."""
    return "Evet" if value else "Hayır"


def format_currency_tr(amount: Optional[float]) -> str:
    """
    Sayısal para tutarını Türkiye standardına (binlik '.', ondalık ',') çevirir.
    Örn: 95000.0 -> "95.000,00 TL"
    """
    if _is_missing(amount):
        return "-"
    # Önce Python standart formatıyla "95,000.00" üretip ardından ',' ve '.' yerini değiştiriyoruz
    formatted = f"{float(amount):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{formatted} TL"


def format_percent_tr(value: Optional[float]) -> str:
    """
    Yüzde değerini Türkçe ondalık virgülüyle biçimlendirir.
    Örn: 68.19 -> "%68,19"
    """
    if _is_missing(value):
        return "-"
    return "%" + f"{float(value):.2f}".replace(".", ",")


def format_date_tr(iso_date: Optional[str]) -> str:
    """
    PostgreSQL ISO tarihini (YYYY-AA-GG) Türkçe (GG.AA.YYYY) formata çevirir.
    Örn: "1982-05-15" -> "15.05.1982"
    """
    if not iso_date:
        return "-"
    raw = str(iso_date).strip()
    try:
        parsed = datetime.strptime(raw[:10], "%Y-%m-%d")
        return parsed.strftime("%d.%m.%Y")
    except ValueError:
        return raw


def parse_datetime_tr(iso_dt: Optional[str]) -> Optional[datetime]:
    """
    PostgreSQL'den UTC olarak gelen ISO zaman damgasını Türkiye saatine (UTC+3)
    çevrilmiş `datetime` nesnesi olarak döndürür. Parse edilemezse None döner.
    """
    if not iso_dt:
        return None
    raw = str(iso_dt).strip()
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(TR_TIMEZONE)
    except ValueError:
        return None


def format_datetime_tr(iso_dt: Optional[str]) -> str:
    """
    PostgreSQL'den UTC olarak gelen zaman damgasını (mikrosaniyeli ISO)
    Türkiye yerel saatine (UTC+3) çevirir ve sade `GG.AA.YYYY SS:DD` döndürür.
    Örn: "2026-12-08 19:20:31.123456" -> "08.12.2026 22:20"
    """
    if not iso_dt:
        return "-"
    parsed = parse_datetime_tr(iso_dt)
    if parsed is not None:
        return parsed.strftime("%d.%m.%Y %H:%M")
    return format_date_tr(str(iso_dt).strip())


def get_customer_table_column_config() -> Dict[str, object]:
    """
    Streamlit st.dataframe sayısal kolonlara otomatik binlik virgül (10,001) ekler.
    `format="%d"` vererek ID, Yaş, Kredi Skoru gibi alanların virgülsüz düz tam sayı
    olarak görünmesini sağlıyoruz.
    """
    return {
        "ID": st.column_config.NumberColumn("ID", format="%d"),
        "T.C. No": st.column_config.TextColumn("T.C. No"),
        "Yaş": st.column_config.NumberColumn("Yaş", format="%d"),
        "Kredi Skoru": st.column_config.NumberColumn("Kredi Skoru", format="%d"),
        "Ürün": st.column_config.NumberColumn("Ürün", format="%d"),
    }
