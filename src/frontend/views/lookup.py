"""
==============================================================================
2. EKRAN: MÜŞTERİ 360° SORGULAMA VE TAHMİN TARİHÇESİ (src/frontend/views/lookup.py)
==============================================================================
Bu ekran iki backend endpoint'ini bir arada kullanır:
1. GET /api/customers/lookup        -> Müşteri ID veya T.C. Kimlik No ile profil +
                                       en son tahmin + Redis/PostgreSQL kaynak bilgisi
2. GET /api/customers/<id>/history  -> O müşterinin geçmişten bugüne tüm tahminleri

Yeni Öğreneceğimiz Streamlit / Plotly Kavramları:
- `with st.form(...)`: Arama kutusuna her karakter yazdığımızda sayfanın yeniden
  çalışmasını engeller; yalnızca "Müşteriyi Ara" butonuna veya Enter'a basınca
  backend'e HTTP isteği gönderir.
- `st.session_state`: Bulunan müşteri ve tarihçe verisini oturum belleğinde
  saklar; böylece başka bir bileşene tıklanınca ekrandaki veriler kaybolmaz.
- `plotly.graph_objects` (`st.plotly_chart`): Üzerine fareyle gelindiğinde
  değerleri gösteren interaktif çizgi grafiği çizer.
- `with st.expander(...)`: İstendiğinde açılıp kapanabilen detay kutusu oluşturur.
==============================================================================
"""

from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.frontend.api_client import ChurnApiClient
from src.frontend.auth_state import handle_api_error, is_admin
from src.frontend.formatters import (
    TR_TIMEZONE,
    format_bool_tr,
    format_currency_tr,
    format_date_tr,
    format_datetime_tr,
    format_gender,
    format_percent_tr,
    parse_datetime_tr,
)


def _render_customer_details(customer: dict) -> None:
    """Bulunan müşterinin üst KPI kartlarını, cache rozetini ve 2 sütunlu profilini çizer."""
    latest = customer.get("latest_prediction") or {}
    full_name = f"{customer.get('first_name', '')} {customer.get('last_name', '')}".strip()
    data_source = customer.get("data_source", "PostgreSQL")

    # --------------------------------------------------------------------------
    # 1. ÜST ÖZET KPI KARTLARI (4 Sütun)
    # --------------------------------------------------------------------------
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric("Ad Soyad", full_name or "-")

    with col2:
        if latest and latest.get("risk_percentage") is not None:
            st.metric("Churn Riski", format_percent_tr(latest["risk_percentage"]))
        else:
            st.metric("Churn Riski", "Tahmin Yok")

    with col3:
        st.metric("Risk Seviyesi", latest.get("risk_level", "-"))

    with col4:
        # Canlı Redis Cache demosunun kalbi: Veri Redis'ten mi yoksa DB'den mi geldi?
        source_badge = "⚡ Redis Cache" if data_source == "Redis Cache" else "🗄️ PostgreSQL"
        st.metric("Veri Kaynağı", source_badge)

    # Kullanıcıya cache davranışını net anlatan bilgilendirme bandı
    if data_source == "Redis Cache":
        st.success(
            "Bu sorgu Redis önbelleğinden (Cache HIT) milisaniyeler içinde getirildi."
        )
    else:
        st.info(
            "Bu sorgu PostgreSQL veritabanından getirildi (Cache MISS). "
            "Aynı müşteriyi tekrar ararsanız Redis Cache üzerinden gelecektir."
        )

    # --------------------------------------------------------------------------
    # 2. MÜŞTERİ PROFİLİ VE HESAP DETAYLARI (2 Sütun)
    # --------------------------------------------------------------------------
    st.subheader("Müşteri Profili & Bankacılık Özeti")
    left_col, right_col = st.columns(2)

    with left_col:
        st.markdown(
            f"- **Müşteri ID:** {customer.get('customer_id', '-')}\n"
            f"- **T.C. Kimlik No:** {customer.get('tc_no', '-')}\n"
            f"- **Cinsiyet:** {format_gender(customer.get('gender'))}\n"
            f"- **Doğum Tarihi:** {format_date_tr(customer.get('date_of_birth'))}\n"
            f"- **Yaş:** {customer.get('age', '-')}\n"
            f"- **Şehir:** {customer.get('city', '-')}"
        )

    with right_col:
        st.markdown(
            f"- **Kredi Skoru:** {customer.get('credit_score', '-')}\n"
            f"- **Bakiye:** {format_currency_tr(customer.get('balance'))}\n"
            f"- **Çalışma Yılı:** {customer.get('tenure', '-')} yıl\n"
            f"- **Ürün Sayısı:** {customer.get('num_of_products', '-')}\n"
            f"- **Kredi Kartı:** {format_bool_tr(bool(customer.get('has_credit_card')))}\n"
            f"- **Aktif Üye:** {format_bool_tr(bool(customer.get('is_active_member')))}\n"
            f"- **Yıllık Maaş:** {format_currency_tr(customer.get('estimated_salary'))}"
        )

    if latest:
        st.caption(
            f"Son Model Versiyonu: `{latest.get('model_version', '-')}` | "
            f"Son Tahmin Tarihi: {format_datetime_tr(latest.get('prediction_date'))}"
        )


def _filter_history_by_time_range(df: pd.DataFrame, time_range: str) -> pd.DataFrame:
    """
    Tahmin tarihçesi kayıtlarını seçilen finans/bankacılık zaman aralığına
    (Tümü, Bugün, Son 1 Hafta, Son 1 Ay, Son 6 Ay, Son 1 Yıl) göre filtreler.
    """
    if time_range == "Tümü":
        return df

    now_tr = datetime.now(TR_TIMEZONE)
    if time_range == "Bugün":
        cutoff = now_tr.replace(hour=0, minute=0, second=0, microsecond=0)
    elif time_range == "Son 1 Hafta":
        cutoff = now_tr - timedelta(days=7)
    elif time_range == "Son 1 Ay":
        cutoff = now_tr - timedelta(days=30)
    elif time_range == "Son 6 Ay":
        cutoff = now_tr - timedelta(days=180)
    else:  # Son 1 Yıl
        cutoff = now_tr - timedelta(days=365)

    parsed_dates = df["prediction_date"].map(parse_datetime_tr)
    mask = parsed_dates.map(lambda dt: dt is not None and dt >= cutoff)
    return df.loc[mask].reset_index(drop=True)


def _render_prediction_history(client: ChurnApiClient, customer_id: int) -> None:
    """Müşterinin geçmiş tahmin grafiğini (zaman aralığı filtreli) ve sayfalamalı ham tablosunu çizer."""
    st.divider()
    st.subheader("Tahmin Tarihçesi (Zaman Çizelgesi)")

    # --------------------------------------------------------------------------
    # 1. GRAFİK BÖLÜMÜ (Tablo sayfalamasından bağımsız son 100 kayıt)
    # --------------------------------------------------------------------------
    chart_result = client.get_customer_history(customer_id, page=1, limit=100)
    if not chart_result.ok:
        handle_api_error(chart_result)
        return

    chart_data = chart_result.data or {}
    chart_history = chart_data.get("history", [])
    total_records = int(chart_data.get("total_records", len(chart_history)))

    if not chart_history:
        st.info("Bu müşteri için henüz kayıtlı tahmin tarihçesi bulunmuyor.")
        return

    chart_df = pd.DataFrame(chart_history)
    # Zamanın soldan sağa (eskiden yeniye) akması için prediction_id'ye göre artan sırala
    if "prediction_id" in chart_df.columns:
        chart_df = chart_df.sort_values("prediction_id", ascending=True).reset_index(drop=True)

    time_range = st.radio(
        "Zaman Aralığı",
        options=["Tümü", "Bugün", "Son 1 Hafta", "Son 1 Ay", "Son 6 Ay", "Son 1 Yıl"],
        horizontal=True,
        key=f"history_time_range_{customer_id}",
    )

    filtered_df = _filter_history_by_time_range(chart_df, time_range)

    if filtered_df.empty:
        st.info(f"'{time_range}' aralığında kayıtlı tahmin bulunamadı.")
    else:
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=filtered_df["prediction_date"].map(format_datetime_tr),
                y=filtered_df["risk_percentage"],
                mode="lines+markers",
                name="Churn Riski (%)",
                line=dict(color="#1f77b4", width=3),
                marker=dict(size=9),
                hovertemplate="<b>Tarih:</b> %{x}<br><b>Risk:</b> %%{y:.2f}<extra></extra>",
            )
        )
        fig.update_layout(
            xaxis_title="Tahmin Tarihi (Türkiye Saati)",
            yaxis_title="Risk Yüzdesi (%)",
            yaxis=dict(range=[0, 100]),
            height=340,
            margin=dict(l=20, r=20, t=20, b=20),
        )
        st.plotly_chart(fig, use_container_width=True)

    # --------------------------------------------------------------------------
    # 2. HAM TAHMİN TARİHÇESİ TABLOSU (Sayfa başına kayıt + Sayfalama burada!)
    # --------------------------------------------------------------------------
    if "lookup_history_page" not in st.session_state:
        st.session_state["lookup_history_page"] = 1
    if "lookup_history_limit_prev" not in st.session_state:
        st.session_state["lookup_history_limit_prev"] = 10

    with st.expander(f"Ham Tahmin Tarihçesi Tablosu (Toplam {total_records} kayıt)"):
        col_limit, _ = st.columns([1.2, 2.8])
        with col_limit:
            limit = st.selectbox(
                "Sayfa başına geçmiş kayıt",
                options=[10, 25, 50],
                index=0,
                key="lookup_history_limit_select",
            )

        if st.session_state["lookup_history_limit_prev"] != limit:
            st.session_state["lookup_history_page"] = 1
            st.session_state["lookup_history_limit_prev"] = limit

        current_page = st.session_state["lookup_history_page"]
        table_result = client.get_customer_history(customer_id, page=current_page, limit=limit)
        if not table_result.ok:
            handle_api_error(table_result)
            return

        table_data = table_result.data or {}
        table_history = table_data.get("history", [])
        total_pages = int(table_data.get("total_pages", 1))
        page = int(table_data.get("page", current_page))

        if table_history:
            tdf = pd.DataFrame(table_history)
            # İş birimleri için anlamsız olan iç DB teknik anahtarı `prediction_id` gizlendi
            column_labels = {
                "prediction_date": "Tahmin Tarihi",
                "risk_percentage": "Risk (%)",
                "churn_probability": "Olasılık (0-1)",
                "predicted_churn": "Churn Tahmini",
                "model_version": "Model Versiyonu",
            }
            available_cols = [col for col in column_labels if col in tdf.columns]
            display_df = tdf[available_cols].rename(columns=column_labels)
            if "Tahmin Tarihi" in display_df.columns:
                display_df["Tahmin Tarihi"] = display_df["Tahmin Tarihi"].map(format_datetime_tr)
            if "Risk (%)" in display_df.columns:
                display_df["Risk (%)"] = display_df["Risk (%)"].map(format_percent_tr)
            if "Olasılık (0-1)" in display_df.columns:
                display_df["Olasılık (0-1)"] = display_df["Olasılık (0-1)"].map(
                    lambda v: "-" if pd.isna(v) else f"{float(v):.4f}".replace(".", ",")
                )
            if "Churn Tahmini" in display_df.columns:
                display_df["Churn Tahmini"] = display_df["Churn Tahmini"].map(format_bool_tr)

            st.dataframe(display_df, use_container_width=True, hide_index=True)

            # Tablo Sayfalama Butonları
            prev_col, info_col, next_col = st.columns([1, 2, 1])
            with prev_col:
                if st.button(
                    "← Önceki",
                    key=f"history_prev_{customer_id}",
                    disabled=(page <= 1),
                    use_container_width=True,
                ):
                    st.session_state["lookup_history_page"] = max(1, page - 1)
                    st.rerun()

            with info_col:
                st.markdown(
                    f"<div style='text-align: center; padding-top: 6px;'>"
                    f"Sayfa <b>{page}</b> / <b>{max(total_pages, 1)}</b> (Toplam <b>{total_records}</b> kayıt)"
                    f"</div>",
                    unsafe_allow_html=True,
                )

            with next_col:
                if st.button(
                    "Sonraki →",
                    key=f"history_next_{customer_id}",
                    disabled=(page >= total_pages),
                    use_container_width=True,
                ):
                    st.session_state["lookup_history_page"] = page + 1
                    st.rerun()


def render_lookup(client: ChurnApiClient) -> None:
    """Müşteri 360° sorgulama ve tarihçe ekranını çizer."""
    st.header("Müşteri 360° & Tahmin Tarihçesi")
    st.caption(
        "Müşteri ID veya T.C. Kimlik Numarası ile tekil müşteri profilini sorgulayın, "
        "verinin Redis Cache'ten mi PostgreSQL'den mi geldiğini görün ve risk geçmişini inceleyin."
    )

    # Oturum belleği (session_state): Sayfa yenilenmelerinde son aranan müşteriyi korur
    if "lookup_customer_data" not in st.session_state:
        st.session_state["lookup_customer_data"] = None
    if "lookup_history_page" not in st.session_state:
        st.session_state["lookup_history_page"] = 1
    if "lookup_rescore_msg" not in st.session_state:
        st.session_state["lookup_rescore_msg"] = None

    # --------------------------------------------------------------------------
    # ARAMA FORMU (with st.form)
    # --------------------------------------------------------------------------
    # Form kullanmazsak metin kutusuna her basılan tuşta API isteği tetiklenebilir.
    # Form sayesinde tüm seçimler yalnızca "Müşteriyi Ara" butonuna basılınca gönderilir.
    with st.form("customer_lookup_form"):
        search_type = st.radio(
            "Arama Yöntemi",
            options=["Müşteri ID", "T.C. Kimlik No"],
            horizontal=True,
        )
        query_value = st.text_input(
            "Aranacak Değer",
            placeholder="Örn: 10001 veya 11 haneli T.C. Kimlik No",
        )
        submitted = st.form_submit_button("Müşteriyi Ara", use_container_width=True)

    # --------------------------------------------------------------------------
    # FORM GÖNDERİLDİĞİNDE ÇALIŞACAK ARAMA MANTIĞI
    # --------------------------------------------------------------------------
    if submitted:
        st.session_state["lookup_rescore_msg"] = None
        st.session_state["lookup_history_page"] = 1
        cleaned = query_value.strip()
        if not cleaned:
            st.warning("Lütfen aramak için bir Müşteri ID veya T.C. Kimlik No girin.")
            return

        if search_type == "Müşteri ID":
            if not cleaned.isdigit() or int(cleaned) < 1:
                st.warning("Müşteri ID pozitif bir tam sayı olmalıdır (ör: 10001).")
                return
            with st.spinner("Müşteri aranıyor..."):
                lookup_result = client.lookup_customer(customer_id=int(cleaned))
        else:
            with st.spinner("Müşteri aranıyor..."):
                lookup_result = client.lookup_customer(tc_no=cleaned)

        if not lookup_result.ok or not lookup_result.data:
            # Eski sonucu temizle ki hatalı aramada bir önceki müşteri ekranda kalmasın
            st.session_state["lookup_customer_data"] = None
            handle_api_error(lookup_result)
            return

        st.session_state["lookup_customer_data"] = lookup_result.data

    # --------------------------------------------------------------------------
    # BULUNAN MÜŞTERİ VARSA EKRANA ÇİZ VE İSTEĞE BAĞLI YENİDEN SKORLAMA SUN
    # --------------------------------------------------------------------------
    saved_customer = st.session_state.get("lookup_customer_data")
    if saved_customer:
        if st.session_state.get("lookup_rescore_msg"):
            st.success(st.session_state["lookup_rescore_msg"])
            st.session_state["lookup_rescore_msg"] = None

        _render_customer_details(saved_customer)

        # Kullanıcının son tahmin tarihini eski görmesi veya değişen yaşı/modeli
        # yansıtmak istemesi durumunda tek tıkla isteğe bağlı yeniden skorlama butonu:
        cid = saved_customer.get("customer_id")
        if cid is not None:
            # Yeniden skorlama veritabanına yazdığı için yalnızca `admin` rolüne açık
            if is_admin():
                if st.button(
                    "🔄 Riski Şimdi Yeniden Hesapla",
                    key=f"rescore_customer_btn_{cid}",
                    use_container_width=True,
                ):
                    with st.spinner("Güncel müşteri verisiyle XGBoost yeniden çalıştırılıyor..."):
                        rescore_result = client.rescore_customer(int(cid))

                    if not rescore_result.ok or not rescore_result.data:
                        handle_api_error(rescore_result)
                    else:
                        updated_customer = rescore_result.data.get("customer")
                        if updated_customer:
                            st.session_state["lookup_customer_data"] = updated_customer
                        st.session_state["lookup_history_page"] = 1
                        st.session_state["lookup_rescore_msg"] = (
                            rescore_result.data.get("message")
                            or "Güncel churn tahmini üretildi ve tarihçeye eklendi."
                        )
                        st.rerun()

            _render_prediction_history(client, int(cid))
