"""
==============================================================================
1. EKRAN: MÜŞTERİ LİSTESİ, RİSK FİLTRESİ VE TOPLU SKORLAMA (src/frontend/views/overview.py)
==============================================================================
Bu ekran tüm müşteri listesi, yüksek riskli müşteriler filtresi, özel risk
aralığı, CSV dışa aktarım ve toplu yeniden skorlama (Batch Scoring) işlemlerini
tek merkezde toplar:

1. Filtreleme Modu (`GET /api/customers`):
   - Risk Seviyesi (`Tümü`, `Düşük`, `Orta`, `Yüksek`) -> `risk_level` parametresi
   - Opsiyonel Özel Risk Aralığı -> `min_risk` / `max_risk` ile kombine filtreleme
2. Toplu Churn Skorlama (st.expander içinde onaylı buton):
   - POST /api/customers/predict-all -> Tüm müşterileri güncel yaşı/profiliyle
     yeniden skorlar, tarihçeye yeni dönem ekler ve Redis önbelleğini temizler.
3. CSV Dışa Aktarım (st.download_button):
   - Seçili filtredeki aktif sayfayı Excel uyumlu (utf-8-sig) CSV olarak indirir.
==============================================================================
"""

import pandas as pd
import streamlit as st

from src.frontend.api_client import ChurnApiClient
from src.frontend.auth_state import handle_api_error, is_admin
from src.frontend.formatters import (
    format_bool_tr,
    format_currency_tr,
    format_datetime_tr,
    format_percent_tr,
    get_customer_table_column_config,
)


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_risk_thresholds(base_url: str) -> tuple[float, float]:
    """
    Modelin gerçek düşük/orta/yüksek risk sınırlarını GET /api/health üzerinden dinamik okur.
    Sunucuya ulaşılamazsa güvenli varsayılan (0.35, 0.65) değerlerini döndürür.
    """
    result = ChurnApiClient(base_url=base_url).get_health()
    data = result.data if isinstance(result.data, dict) else {}
    thresholds = data.get("risk_thresholds") if isinstance(data, dict) else {}
    if isinstance(thresholds, dict):
        medium_min = float(thresholds.get("medium_min", 0.35))
        high_min = float(thresholds.get("high_min", 0.65))
        return medium_min, high_min
    return 0.35, 0.65


def render_overview(client: ChurnApiClient) -> None:
    """Müşteri listesi, 3'lü risk filtresi, CSV indir, toplu skorlama ve sayfalama ekranı."""
    st.header("Müşteri Listesi & Risk Takibi")
    if is_admin():
        st.caption(
            "Tüm müşterileri listeleyebilir, yalnızca yüksek risklileri veya özel bir "
            "risk aralığını filtreleyebilir, sayfayı CSV olarak indirebilir ve toplu "
            "churn skorlaması çalıştırabilirsiniz."
        )
    else:
        st.caption(
            "Tüm müşterileri listeleyebilir, yalnızca yüksek risklileri veya özel bir "
            "risk aralığını filtreleyebilir ve aktif sayfayı CSV olarak indirebilirsiniz."
        )

    # --------------------------------------------------------------------------
    # 1. OTURUM BELLEĞİ (st.session_state) İLE SAYFA VE MESAJ DURUMU KORUMA
    # --------------------------------------------------------------------------
    if "overview_page" not in st.session_state:
        st.session_state["overview_page"] = 1
    if "overview_filter_sig" not in st.session_state:
        st.session_state["overview_filter_sig"] = None
    if "overview_batch_msg" not in st.session_state:
        st.session_state["overview_batch_msg"] = None

    # Bir önceki işlemde toplu skorlama yapıldıysa kullanıcıya başarı mesajını göster
    if st.session_state.get("overview_batch_msg"):
        st.success(st.session_state["overview_batch_msg"])
        st.session_state["overview_batch_msg"] = None

    # --------------------------------------------------------------------------
    # 2. TOPLU CHURN SKORLAMA PANELİ (Yalnızca admin rolüne gösterilir)
    # --------------------------------------------------------------------------
    # Yanlışlıkla tüm veritabanını skorlamayı engellemek için işlemi açılır kutu
    # ve onay kutucuğu arkasında güvenli hale getiriyoruz.
    if is_admin():
        with st.expander("⚙️ Toplu Churn Skorlama (Tüm Müşteriler)"):
            st.caption(
                "Veritabanındaki tüm müşterilerin güncel yaşı ve hesap bilgileriyle "
                "XGBoost modeli topluca çalıştırılır, tahmin tarihçesine yeni dönem "
                "kaydı eklenir ve Redis önbelleği temizlenir."
            )
            confirm_batch = st.checkbox(
                "Tüm müşteriler için toplu churn skorlamasını başlatmayı onaylıyorum",
                key="confirm_batch_rescore",
            )
            if st.button(
                "🔄 Tüm Müşterileri Yeniden Skorla",
                disabled=not confirm_batch,
                use_container_width=True,
            ):
                with st.spinner("Tüm müşteriler XGBoost ile yeniden skorlanıyor..."):
                    batch_result = client.rescore_all_customers()

                if not batch_result.ok or not batch_result.data:
                    handle_api_error(batch_result)
                else:
                    bdata = batch_result.data
                    st.session_state["overview_batch_msg"] = (
                        f"{bdata.get('message', 'Toplu skorlama tamamlandı.')} | "
                        f"Riskli Müşteri: {bdata.get('risky_count', 0)} | "
                        f"Süre: {bdata.get('duration_seconds', 0)} sn"
                    )
                    st.rerun()

    # --------------------------------------------------------------------------
    # 3. ÜST FİLTRE ÇUBUĞU (Dinamik Risk Seviyesi + Otomatik Sınırlı Risk Aralığı)
    # --------------------------------------------------------------------------
    # Modelin güncel eşik değerlerini backend'den çekiyoruz; böylece hem selectbox
    # etiketlerinde gerçek aralıklar yazar hem de "Özel risk aralığı ekle" slider'ı
    # seçili risk seviyesinin kendi aralığına otomatik kilitlenir.
    medium_min, high_min = _fetch_risk_thresholds(client.base_url)
    med_r = round(medium_min, 2)
    high_r = round(high_min, 2)

    risk_level_options = {
        "Tümü (0.00 - 1.00)": (None, 0.0, 1.0),
        f"Yüksek Risk ({high_min:.2f} - 1.00)": ("high", high_r, 1.0),
        f"Orta Risk ({medium_min:.2f} - {high_min:.2f})": ("medium", med_r, high_r),
        f"Düşük Risk (0.00 - {medium_min:.2f})": ("low", 0.0, med_r),
    }

    col_level, col_range, col_limit = st.columns([1.45, 1.65, 0.9])

    with col_level:
        risk_level_label = st.selectbox(
            "Risk Seviyesi",
            options=list(risk_level_options.keys()),
            index=0,
        )
        selected_risk_level, bound_min, bound_max = risk_level_options[risk_level_label]

    with col_range:
        use_risk_range = st.checkbox("Özel risk aralığı ekle", value=False)
        if use_risk_range:
            # key içinde risk seviyesini kullanıyoruz ki seviye değişince slider yeni
            # [bound_min, bound_max] aralığına temizce sıfırlansın ve sınır hatası vermesin.
            min_risk, max_risk = st.slider(
                f"Churn Olasılık Aralığı ({bound_min:.2f} - {bound_max:.2f})",
                min_value=float(bound_min),
                max_value=float(bound_max),
                value=(float(bound_min), float(bound_max)),
                step=0.01,
                key=f"overview_risk_slider_{selected_risk_level or 'all'}",
            )
        else:
            min_risk = None
            max_risk = None
            st.caption(f"Seçili seviye aralığı: {bound_min:.2f} - {bound_max:.2f}")

    with col_limit:
        limit = st.selectbox(
            "Sayfa başına kayıt",
            options=[25, 50, 100],
            index=1,  # Varsayılan: 50
        )

    # Filtrelerden herhangi biri değiştiyse 1. sayfaya sıfırla
    current_sig = (selected_risk_level, use_risk_range, min_risk, max_risk, limit)
    if st.session_state["overview_filter_sig"] is not None:
        if st.session_state["overview_filter_sig"] != current_sig:
            st.session_state["overview_page"] = 1
    st.session_state["overview_filter_sig"] = current_sig

    current_page = st.session_state["overview_page"]

    # --------------------------------------------------------------------------
    # 4. FLASK API ÇAĞRISI (GET /api/customers)
    # --------------------------------------------------------------------------
    with st.spinner("Müşteriler yükleniyor..."):
        result = client.get_all_customers(
            page=current_page,
            limit=limit,
            min_risk=min_risk,
            max_risk=max_risk,
            risk_level=selected_risk_level,
        )

    if not result.ok:
        handle_api_error(result)
        return

    data = result.data or {}
    items = data.get("items", [])
    total_count = int(data.get("total_count", 0))
    total_pages = int(data.get("total_pages", 0))
    page = int(data.get("page", current_page))

    # --------------------------------------------------------------------------
    # 5. ÖZET KPI METRİK KARTLARI
    # --------------------------------------------------------------------------
    kpi1, kpi2, kpi3 = st.columns(3)
    with kpi1:
        st.metric("Toplam Müşteri", f"{total_count:,}".replace(",", "."))
    with kpi2:
        st.metric("Sayfa", f"{page} / {max(total_pages, 1)}")
    with kpi3:
        parts = []
        if selected_risk_level is not None:
            parts.append(risk_level_label.split(" (")[0])
        if min_risk is not None and max_risk is not None:
            parts.append(f"{min_risk:.2f}-{max_risk:.2f}")
        elif selected_risk_level is not None:
            parts.append(f"{bound_min:.2f}-{bound_max:.2f}")
        st.metric("Aktif Filtre", " | ".join(parts) if parts else "Tümü")

    # --------------------------------------------------------------------------
    # 6. VERİ TABLOSU VE CSV İNDİRME BUTONU
    # --------------------------------------------------------------------------
    if not items:
        st.info("Seçilen kriterlere uygun müşteri kaydı bulunamadı.")
        return

    df = pd.DataFrame(items)
    column_labels = {
        "customer_id": "ID",
        "tc_no": "T.C. No",
        "full_name": "Ad Soyad",
        "city": "Şehir",
        "age": "Yaş",
        "credit_score": "Kredi Skoru",
        "balance": "Bakiye",
        "num_of_products": "Ürün",
        "is_active_member": "Aktif",
        "risk_percentage": "Risk (%)",
        "predicted_churn": "Churn Riski",
        "prediction_date": "Tahmin Tarihi",
    }
    available_cols = [col for col in column_labels if col in df.columns]
    display_df = df[available_cols].rename(columns=column_labels)

    # Para, yüzde, mantıksal alanlar ve tarih kolonlarını Türkiye biçimine çevir
    if "Bakiye" in display_df.columns:
        display_df["Bakiye"] = display_df["Bakiye"].map(format_currency_tr)
    if "Aktif" in display_df.columns:
        display_df["Aktif"] = display_df["Aktif"].map(
            lambda v: "-" if pd.isna(v) else format_bool_tr(bool(v))
        )
    if "Churn Riski" in display_df.columns:
        display_df["Churn Riski"] = display_df["Churn Riski"].map(
            lambda v: "-" if pd.isna(v) else format_bool_tr(bool(v))
        )
    if "Risk (%)" in display_df.columns:
        display_df["Risk (%)"] = display_df["Risk (%)"].map(format_percent_tr)
    if "Tahmin Tarihi" in display_df.columns:
        display_df["Tahmin Tarihi"] = display_df["Tahmin Tarihi"].map(format_datetime_tr)

    # Excel uyumlu UTF-8 BOM ile CSV indirme butonu
    csv_bytes = display_df.to_csv(index=False).encode("utf-8-sig")
    file_prefix = f"{selected_risk_level}_riskli_musteriler" if selected_risk_level else "musteriler"
    st.download_button(
        label="📥 Bu Sayfayı CSV Olarak İndir",
        data=csv_bytes,
        file_name=f"{file_prefix}_sayfa_{page}.csv",
        mime="text/csv",
    )

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True,
        column_config=get_customer_table_column_config(),
    )

    # --------------------------------------------------------------------------
    # 7. ALT SAYFALAMA (PAGINATION) BUTONLARI
    # --------------------------------------------------------------------------
    st.divider()
    prev_col, info_col, next_col = st.columns([1, 2, 1])

    with prev_col:
        if st.button("← Önceki Sayfa", disabled=(page <= 1), use_container_width=True):
            st.session_state["overview_page"] = max(1, page - 1)
            st.rerun()

    with info_col:
        st.markdown(
            f"<div style='text-align: center; padding-top: 6px;'>"
            f"Sayfa <b>{page}</b> / <b>{max(total_pages, 1)}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )

    with next_col:
        if st.button(
            "Sonraki Sayfa →",
            disabled=(page >= total_pages),
            use_container_width=True,
        ):
            st.session_state["overview_page"] = page + 1
            st.rerun()
