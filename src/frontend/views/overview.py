"""
==============================================================================
1. EKRAN: GENEL BAKIŞ VE TÜM MÜŞTERİLER LİSTESİ (frontend/views/overview.py)
==============================================================================
Backend'deki `GET /api/customers` endpoint'ini kullanarak veritabanındaki
müşterileri sayfa sayfa (paging) ve isteğe bağlı risk aralığı filtresiyle
ekranda listeler.

Streamlit Hatırlatması:
Kullanıcı bir checkbox'a, slider'a veya butona her bastığında Streamlit bu
fonksiyonu en baştan yeniden çalıştırır. Bu yüzden kaçıncı sayfada olduğumuzu
sıradan bir Python değişkeninde değil, `st.session_state` (oturum belleği)
içinde saklarız.
==============================================================================
"""

import pandas as pd
import streamlit as st

from frontend.api_client import ChurnApiClient


def render_overview(client: ChurnApiClient) -> None:
    """Tüm müşteriler ekranını (filtreler + KPI kartları + tablo + sayfalama) çizer."""
    st.header("Müşteri Listesi")
    st.caption(
        "Veritabanındaki müşterileri sayfa sayfa inceleyebilir, isterseniz "
        "churn olasılık aralığına (0.00 - 1.00) göre filtreleyebilirsiniz."
    )

    # --------------------------------------------------------------------------
    # 1. OTURUM BELLEĞİ (st.session_state) İLE SAYFA DURUMUNU KORUMA
    # --------------------------------------------------------------------------
    # Sayfa ilk kez açılıyorsa başlangıç değerlerini tanımlıyoruz.
    if "overview_page" not in st.session_state:
        st.session_state["overview_page"] = 1
    if "overview_filter_sig" not in st.session_state:
        st.session_state["overview_filter_sig"] = None

    # --------------------------------------------------------------------------
    # 2. ÜST FİLTRE ÇUBUĞU (3 Sütunlu Yerleşim)
    # --------------------------------------------------------------------------
    col_check, col_slider, col_limit = st.columns([1.2, 2.3, 1.0])

    with col_check:
        # Checkbox işaretlenmezse backend'e min_risk / max_risk gönderilmez
        use_risk_filter = st.checkbox("Risk aralığı filtresi uygula", value=False)

    with col_slider:
        if use_risk_filter:
            # İki uçlu slider: (min_risk, max_risk) şeklinde demet (tuple) döndürür
            min_risk, max_risk = st.slider(
                "Churn Olasılık Aralığı (0.00 - 1.00)",
                min_value=0.0,
                max_value=1.0,
                value=(0.35, 1.00),
                step=0.05,
            )
        else:
            min_risk = None
            max_risk = None
            st.caption("Risk filtresi kapalı — tüm müşteriler listeleniyor.")

    with col_limit:
        # index=1 -> options listesindeki 2. elemanı (50) varsayılan yapar
        limit = st.selectbox(
            "Sayfa başına kayıt",
            options=[25, 50, 100],
            index=1,
        )

    # Eğer kullanıcı filtreyi veya sayfa limitini değiştirdiyse 1. sayfaya dön!
    # Aksi halde 150. sayfadayken dar bir filtre seçerse boş sayfa görür.
    current_sig = (use_risk_filter, min_risk, max_risk, limit)
    if st.session_state["overview_filter_sig"] is not None:
        if st.session_state["overview_filter_sig"] != current_sig:
            st.session_state["overview_page"] = 1
    st.session_state["overview_filter_sig"] = current_sig

    current_page = st.session_state["overview_page"]

    # --------------------------------------------------------------------------
    # 3. FLASK API ÇAĞRISI (GET /api/customers)
    # --------------------------------------------------------------------------
    # st.spinner: API cevabı gelene kadar ekranda dönen yükleniyor animasyonu gösterir
    with st.spinner("Müşteriler yükleniyor..."):
        result = client.get_all_customers(
            page=current_page,
            limit=limit,
            min_risk=min_risk,
            max_risk=max_risk,
        )

    # Hata varsa (ör. API kapalı veya geçersiz aralık) güzel Markdown kutusuyla göster
    if not result.ok:
        st.error(result.format_error_markdown())
        return

    data = result.data or {}
    items = data.get("items", [])
    total_count = int(data.get("total_count", 0))
    total_pages = int(data.get("total_pages", 0))
    page = int(data.get("page", current_page))

    # --------------------------------------------------------------------------
    # 4. ÖZET KPI METRİK KARTLARI
    # --------------------------------------------------------------------------
    kpi1, kpi2, kpi3 = st.columns(3)
    with kpi1:
        # Binlik ayraç olarak nokta kullanarak okunabilirliği artır (ör. 10.000)
        st.metric("Toplam Müşteri", f"{total_count:,}".replace(",", "."))
    with kpi2:
        st.metric("Sayfa", f"{page} / {max(total_pages, 1)}")
    with kpi3:
        filter_label = (
            f"{min_risk:.2f} - {max_risk:.2f}"
            if (min_risk is not None and max_risk is not None)
            else "Tümü"
        )
        st.metric("Aktif Risk Filtresi", filter_label)

    # --------------------------------------------------------------------------
    # 5. VERİ TABLOSU GÖSTERİMİ
    # --------------------------------------------------------------------------
    if not items:
        st.info("Seçilen kriterlere uygun müşteri kaydı bulunamadı.")
        return

    # API'den gelen liste sözlüklerini pandas DataFrame'e çeviriyoruz
    df = pd.DataFrame(items)

    # Sadece göstermek istediğimiz kolonları seçip Türkçe başlıklara eşleyelim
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
    }
    available_cols = [col for col in column_labels if col in df.columns]
    display_df = df[available_cols].rename(columns=column_labels)

    # hide_index=True -> sol baştaki 0, 1, 2... pandas satır numaralarını gizler
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    # --------------------------------------------------------------------------
    # 6. ALT SAYFALAMA (PAGINATION) BUTONLARI
    # --------------------------------------------------------------------------
    st.divider()
    prev_col, info_col, next_col = st.columns([1, 2, 1])

    with prev_col:
        # İlk sayfadaysak "Önceki Sayfa" butonunu tıklanamaz yap (disabled=True)
        if st.button("← Önceki Sayfa", disabled=(page <= 1), use_container_width=True):
            st.session_state["overview_page"] = max(1, page - 1)
            # st.rerun(): Yeni sayfa numarasıyla ekranı anında yeniden çizdirir
            st.rerun()

    with info_col:
        st.markdown(
            f"<div style='text-align: center; padding-top: 6px;'>"
            f"Sayfa <b>{page}</b> / <b>{max(total_pages, 1)}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )

    with next_col:
        # Son sayfadaysak "Sonraki Sayfa" butonunu devre dışı bırak
        if st.button(
            "Sonraki Sayfa →",
            disabled=(page >= total_pages),
            use_container_width=True,
        ):
            st.session_state["overview_page"] = page + 1
            st.rerun()
