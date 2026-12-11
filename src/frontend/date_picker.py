"""
==============================================================================
ÖZEL TÜRKÇE TAKVİM VE 10'LU YIL SEÇİCİ BİLEŞENİ (src/frontend/date_picker.py)
==============================================================================
Streamlit'in yerleşik `st.date_input` takvimi, yıl seçerken yalnızca seçili yılın
etrafındaki dar bir listeyi açtığı için 1990'dan 2000'li yıllara geçmek zorlaşır.
Statik Gün/Ay/Yıl kutuları ise 31 Şubat gibi geçersiz günlerin seçilmesine
izin verir.

Bu modül `st.popover` + `@st.fragment` kullanarak modern bir takvim deneyimi sunar:
1. Gün Görünümü  : Seçili ayın gerçek takvim günleri (28/29/30/31 -> 31 Şubat imkansız).
2. Ay Görünümü   : Ay adına tıklanınca 12 aylık ızgara açılır.
3. 10'lu Yıl Izgarası: Yıl başlığına tıklanınca `◀ 1990 - 1999 ▶` şeklinde
   10 yıllık sekme açılır; sağa/sola kaydırarak tek tıkla yıl seçilir.
4. Dinamik 18–100 Yaş Sınırı: Her yeni takvim yılında `date.today()` üzerinden
   otomatik olarak güncellenir (2026 -> 2008, 2027 -> 2009).
==============================================================================
"""

import calendar
from datetime import date
from typing import Optional, Tuple

import streamlit as st

TURKISH_MONTHS = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]

TURKISH_MONTHS_SHORT = [
    "Oca", "Şub", "Mar", "Nis", "May", "Haz",
    "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara",
]

TURKISH_WEEKDAYS_SHORT = ["Pt", "Sa", "Ça", "Pe", "Cu", "Ct", "Pa"]


def _shift_years(ref_date: date, years: int) -> date:
    """Artık yıl (29 Şubat) taşması olmadan güvenli yıl ekleme/çıkarma yapar."""
    target_year = ref_date.year + years
    max_day = calendar.monthrange(target_year, ref_date.month)[1]
    return date(target_year, ref_date.month, min(ref_date.day, max_day))


def get_valid_dob_bounds(today: Optional[date] = None) -> Tuple[date, date]:
    """
    18–100 yaş kuralına uygun (en eski, en yeni) doğum tarihi sınırlarını döner.
    Her yeni yılda bugünün tarihine göre otomatik olarak ileri kayar.
    """
    ref = today or date.today()
    min_dob = date(ref.year - 100, 1, 1)
    max_dob = _shift_years(ref, -18)
    return min_dob, max_dob


def calculate_age(dob: date, today: Optional[date] = None) -> int:
    """Backend ile birebir aynı tam yaş hesabını yapar."""
    ref = today or date.today()
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def get_decade_years(decade_start: int) -> list[int]:
    """Verilen onluk başlangıcından (ör. 1990) 10 ardışık yıl listesi döner."""
    return list(range(decade_start, decade_start + 10))


def clamp_year_month(
    year: int, month: int, min_dob: date, max_dob: date
) -> Tuple[int, int]:
    """Yıl ve ayı izin verilen [min_dob, max_dob] ay penceresinin içine sabitler."""
    if year < min_dob.year:
        return min_dob.year, min_dob.month
    if year > max_dob.year:
        return max_dob.year, max_dob.month
    if year == min_dob.year and month < min_dob.month:
        return year, min_dob.month
    if year == max_dob.year and month > max_dob.month:
        return year, max_dob.month
    return year, month


def _clamp_date(target: date, min_dob: date, max_dob: date) -> date:
    """Tarihi [min_dob, max_dob] aralığına kırpar."""
    if target < min_dob:
        return min_dob
    if target > max_dob:
        return max_dob
    return target


def _render_days_view(prefix: str, min_dob: date, max_dob: date) -> None:
    """Gerçek aylık takvim günlerini (28/29/30/31) ve Ay/Yıl başlıklarını çizer."""
    view_year = int(st.session_state[f"{prefix}_view_year"])
    view_month = int(st.session_state[f"{prefix}_view_month"])
    selected_dob: date = st.session_state[f"{prefix}_value"]

    at_min_month = (view_year, view_month) <= (min_dob.year, min_dob.month)
    at_max_month = (view_year, view_month) >= (max_dob.year, max_dob.month)

    prev_col, month_col, year_col, next_col = st.columns([0.8, 2.0, 1.4, 0.8])
    with prev_col:
        if st.button("◀", key=f"{prefix}_prev_m", disabled=at_min_month, use_container_width=True):
            new_y, new_m = (view_year - 1, 12) if view_month == 1 else (view_year, view_month - 1)
            new_y, new_m = clamp_year_month(new_y, new_m, min_dob, max_dob)
            st.session_state[f"{prefix}_view_year"] = new_y
            st.session_state[f"{prefix}_view_month"] = new_m
            st.rerun(scope="fragment")

    with month_col:
        if st.button(
            f"{TURKISH_MONTHS[view_month - 1]} ▾",
            key=f"{prefix}_open_months",
            use_container_width=True,
        ):
            st.session_state[f"{prefix}_mode"] = "months"
            st.rerun(scope="fragment")

    with year_col:
        if st.button(f"{view_year} ▾", key=f"{prefix}_open_years", use_container_width=True):
            st.session_state[f"{prefix}_decade_start"] = (view_year // 10) * 10
            st.session_state[f"{prefix}_mode"] = "years"
            st.rerun(scope="fragment")

    with next_col:
        if st.button("▶", key=f"{prefix}_next_m", disabled=at_max_month, use_container_width=True):
            new_y, new_m = (view_year + 1, 1) if view_month == 12 else (view_year, view_month + 1)
            new_y, new_m = clamp_year_month(new_y, new_m, min_dob, max_dob)
            st.session_state[f"{prefix}_view_year"] = new_y
            st.session_state[f"{prefix}_view_month"] = new_m
            st.rerun(scope="fragment")

    # Haftanın günleri başlığı (Pazartesi -> Pazar)
    day_headers = st.columns(7)
    for idx, day_name in enumerate(TURKISH_WEEKDAYS_SHORT):
        day_headers[idx].markdown(
            f"<div style='text-align:center;font-size:0.78rem;opacity:0.75;margin-bottom:2px;'>{day_name}</div>",
            unsafe_allow_html=True,
        )

    # Ayın gerçek haftalarını çiz (0 olan hücreler önceki/sonraki ay boşluğudur)
    for week_idx, week in enumerate(calendar.monthcalendar(view_year, view_month)):
        cols = st.columns(7)
        for col_idx, day_num in enumerate(week):
            if day_num == 0:
                cols[col_idx].write("")
                continue

            candidate = date(view_year, view_month, day_num)
            is_selected = candidate == selected_dob
            is_disabled = candidate < min_dob or candidate > max_dob

            if cols[col_idx].button(
                str(day_num),
                key=f"{prefix}_d_{view_year}_{view_month}_{day_num}",
                type="primary" if is_selected else "secondary",
                disabled=is_disabled,
                use_container_width=True,
            ):
                st.session_state[f"{prefix}_value"] = candidate
                st.rerun(scope="fragment")


def _render_months_view(prefix: str, min_dob: date, max_dob: date) -> None:
    """12 aylık ızgara görünümünü ve üstte 10'lu yıl seçiciye geçiş butonunu çizer."""
    view_year = int(st.session_state[f"{prefix}_view_year"])
    view_month = int(st.session_state[f"{prefix}_view_month"])

    prev_col, year_col, next_col = st.columns([0.9, 3.2, 0.9])
    with prev_col:
        if st.button(
            "◀",
            key=f"{prefix}_m_prev_y",
            disabled=(view_year <= min_dob.year),
            use_container_width=True,
        ):
            new_y, new_m = clamp_year_month(view_year - 1, view_month, min_dob, max_dob)
            st.session_state[f"{prefix}_view_year"] = new_y
            st.session_state[f"{prefix}_view_month"] = new_m
            st.rerun(scope="fragment")

    with year_col:
        if st.button(f"{view_year} ▾", key=f"{prefix}_m_to_years", use_container_width=True):
            st.session_state[f"{prefix}_decade_start"] = (view_year // 10) * 10
            st.session_state[f"{prefix}_mode"] = "years"
            st.rerun(scope="fragment")

    with next_col:
        if st.button(
            "▶",
            key=f"{prefix}_m_next_y",
            disabled=(view_year >= max_dob.year),
            use_container_width=True,
        ):
            new_y, new_m = clamp_year_month(view_year + 1, view_month, min_dob, max_dob)
            st.session_state[f"{prefix}_view_year"] = new_y
            st.session_state[f"{prefix}_view_month"] = new_m
            st.rerun(scope="fragment")

    # 3 satır x 4 sütun = 12 ay
    for row_idx in range(3):
        cols = st.columns(4)
        for col_idx in range(4):
            month_num = row_idx * 4 + col_idx + 1
            first_day = date(view_year, month_num, 1)
            last_day = date(view_year, month_num, calendar.monthrange(view_year, month_num)[1])
            is_disabled = last_day < min_dob or first_day > max_dob

            if cols[col_idx].button(
                TURKISH_MONTHS_SHORT[month_num - 1],
                key=f"{prefix}_m_{view_year}_{month_num}",
                type="primary" if month_num == view_month else "secondary",
                disabled=is_disabled,
                use_container_width=True,
            ):
                st.session_state[f"{prefix}_view_month"] = month_num
                st.session_state[f"{prefix}_mode"] = "days"
                st.rerun(scope="fragment")

    if st.button("← Günlere Dön", key=f"{prefix}_m_back", use_container_width=True):
        st.session_state[f"{prefix}_mode"] = "days"
        st.rerun(scope="fragment")


def _render_years_view(prefix: str, min_dob: date, max_dob: date) -> None:
    """◀ 1990 - 1999 ▶ şeklinde sağa-sola kaydırmalı 10'lu yıl ızgarası çizer."""
    view_year = int(st.session_state[f"{prefix}_view_year"])
    view_month = int(st.session_state[f"{prefix}_view_month"])
    decade_start = int(st.session_state[f"{prefix}_decade_start"])
    decade_end = decade_start + 9

    prev_col, title_col, next_col = st.columns([0.9, 3.2, 0.9])
    with prev_col:
        if st.button(
            "◀",
            key=f"{prefix}_prev_dec",
            disabled=(decade_start - 1 < min_dob.year),
            use_container_width=True,
        ):
            st.session_state[f"{prefix}_decade_start"] = decade_start - 10
            st.rerun(scope="fragment")

    with title_col:
        st.markdown(
            f"<div style='text-align:center;font-weight:600;padding-top:6px;'>{decade_start} - {decade_end}</div>",
            unsafe_allow_html=True,
        )

    with next_col:
        if st.button(
            "▶",
            key=f"{prefix}_next_dec",
            disabled=(decade_end + 1 > max_dob.year),
            use_container_width=True,
        ):
            st.session_state[f"{prefix}_decade_start"] = decade_start + 10
            st.rerun(scope="fragment")

    # 2 satır x 5 sütun = 10 yıl
    years = get_decade_years(decade_start)
    for row_idx in range(2):
        cols = st.columns(5)
        for col_idx in range(5):
            yr = years[row_idx * 5 + col_idx]
            is_disabled = yr < min_dob.year or yr > max_dob.year
            if cols[col_idx].button(
                str(yr),
                key=f"{prefix}_y_{yr}",
                type="primary" if yr == view_year else "secondary",
                disabled=is_disabled,
                use_container_width=True,
            ):
                new_y, new_m = clamp_year_month(yr, view_month, min_dob, max_dob)
                st.session_state[f"{prefix}_view_year"] = new_y
                st.session_state[f"{prefix}_view_month"] = new_m
                st.session_state[f"{prefix}_mode"] = "months"
                st.rerun(scope="fragment")

    if st.button("← Günlere Dön", key=f"{prefix}_y_back", use_container_width=True):
        st.session_state[f"{prefix}_mode"] = "days"
        st.rerun(scope="fragment")


@st.fragment
def render_turkish_date_picker(
    label: str,
    key_prefix: str = "dob",
    default_date: date = date(1990, 5, 15),
) -> date:
    """
    Açılır kutu (`st.popover`) içinde 10'lu yıl sekmesi ve gerçek takvim günleri
    sunan izole `@st.fragment` tarih seçicisi. Seçilen tarihi `session_state`
    içinde `{key_prefix}_value` anahtarına yazar.
    """
    min_dob, max_dob = get_valid_dob_bounds()
    initial_dob = _clamp_date(default_date, min_dob, max_dob)

    if f"{key_prefix}_value" not in st.session_state:
        st.session_state[f"{key_prefix}_value"] = initial_dob
    if f"{key_prefix}_view_year" not in st.session_state:
        st.session_state[f"{key_prefix}_view_year"] = initial_dob.year
    if f"{key_prefix}_view_month" not in st.session_state:
        st.session_state[f"{key_prefix}_view_month"] = initial_dob.month
    if f"{key_prefix}_mode" not in st.session_state:
        st.session_state[f"{key_prefix}_mode"] = "days"
    if f"{key_prefix}_decade_start" not in st.session_state:
        st.session_state[f"{key_prefix}_decade_start"] = (initial_dob.year // 10) * 10

    selected_dob: date = _clamp_date(
        st.session_state[f"{key_prefix}_value"], min_dob, max_dob
    )
    st.session_state[f"{key_prefix}_value"] = selected_dob
    age = calculate_age(selected_dob)

    st.markdown(
        f"<div style='font-size:0.875rem;margin-bottom:0.25rem;'>"
        f"{label} ({min_dob.year} - {max_dob.year})</div>",
        unsafe_allow_html=True,
    )
    with st.popover(
        f"📅 {selected_dob.strftime('%d.%m.%Y')}  ({age} yaş)",
        use_container_width=True,
    ):
        mode = st.session_state[f"{key_prefix}_mode"]
        if mode == "years":
            _render_years_view(key_prefix, min_dob, max_dob)
        elif mode == "months":
            _render_months_view(key_prefix, min_dob, max_dob)
        else:
            _render_days_view(key_prefix, min_dob, max_dob)

        st.caption(
            "Yıl adına tıklayarak 10'lu yıl sekmesine (`◀ / ▶`) geçebilirsiniz."
        )

    return selected_dob
