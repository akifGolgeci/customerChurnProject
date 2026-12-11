"""
==============================================================================
4. EKRAN: CANLI CHURN SİMÜLASYONU (src/frontend/views/simulation.py)
==============================================================================
Backend'deki `POST /api/predict` endpoint'ini kullanarak veritabanına hiçbir
kayıt eklemeden "What-If" (Ya şöyle olsaydı?) senaryolarını test eder.

Örneğin banka personeli: "Müşterinin ürün sayısını 3'ten 1'e düşürürsem veya
aktiflik durumunu kapatırsam churn riski ne kadar değişir?" sorusunu burada
anında deneyebilir.

Yeni Öğreneceğimiz Plotly Kavramları:
- `go.Indicator(mode="gauge+number")`: Otomobil hız göstergesine benzeyen kadran
  (Gauge) grafiği. Yeşil/Sarı/Kırmızı risk bölgelerini ve modelin karar eşiğini çizer.
- `go.Bar(..., orientation="h")`: Modelin karar verirken en çok dikkat ettiği
  özelliklerin ağırlıklarını yatay çubuk grafikle gösterir.
==============================================================================
"""

import plotly.graph_objects as go
import streamlit as st

from src.frontend.api_client import ChurnApiClient
from src.frontend.auth_state import handle_api_error
from src.frontend.formatters import (
    MAX_BALANCE,
    MAX_ESTIMATED_SALARY,
    TR_TO_GENDER,
    format_percent_tr,
)


def _render_gauge_chart(risk_percentage: float, threshold_pct: float) -> None:
    """0-100 arası hız göstergesi (Gauge) ve model karar eşiği çizgisini çizer."""
    # Dolgu çubuğunu risk seviyesine göre canlı renklendir (koyu temada net görünsün)
    if risk_percentage >= threshold_pct:
        bar_color = "#ef4444"
    elif risk_percentage >= 35.0:
        bar_color = "#f59e0b"
    else:
        bar_color = "#22c55e"

    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=risk_percentage,
            number={"prefix": "%", "valueformat": ".2f"},
            title={"text": "Tahmini Churn Riski"},
            gauge={
                "axis": {"range": [0, 100]},
                "bar": {"color": bar_color, "thickness": 0.65},
                # 3 yumuşak arka plan bandı: Yeşil (0-35), Sarı (35-eşik), Kırmızı (eşik-100)
                "steps": [
                    {"range": [0, 35], "color": "rgba(34, 197, 94, 0.22)"},
                    {"range": [35, threshold_pct], "color": "rgba(245, 158, 11, 0.22)"},
                    {"range": [threshold_pct, 100], "color": "rgba(239, 68, 68, 0.22)"},
                ],
                # Modelin optimum karar sınırını açık renkli ince çizgiyle işaretle
                "threshold": {
                    "line": {"color": "#e5e7eb", "width": 3},
                    "thickness": 0.85,
                    "value": threshold_pct,
                },
            },
        )
    )
    # separators=",." -> Sayıyı Türkçe (%97,13) gösterir; l=40, r=45 -> 0 ve 100 uçları kesilmez
    fig.update_layout(
        separators=",.",
        height=290,
        margin=dict(l=40, r=45, t=55, b=15),
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption(
        f"Renkli dolgu çubuğu müşterinin tahmin edilen riskini ({format_percent_tr(risk_percentage)}), "
        f"dikey beyaz çizgi ise modelin karar eşiğini ({format_percent_tr(threshold_pct)}) gösterir."
    )


def _render_risk_factors_chart(risk_factors: list) -> None:
    """Backend'den gelen risk faktörlerini yatay bar grafiği (go.Bar) ile çizer."""
    if not risk_factors:
        return

    # Çubukları önem puanına göre büyükten küçüğe sırala ki en etkili faktör en üstte kalsın
    sorted_factors = sorted(
        risk_factors,
        key=lambda item: float(item.get("impact_score", 0.0)),
        reverse=True,
    )

    # Etiketlerde hem faktör adını hem müşterinin değerini göster (ör: "Ürün Sayısı (3 Ürün)")
    labels = [f"{item.get('factor', '')} ({item.get('value', '')})" for item in sorted_factors]
    scores = [float(item.get("impact_score", 0.0)) for item in sorted_factors]
    statuses = [item.get("status", "Güvenli") for item in sorted_factors]
    colors = ["#dc2626" if s == "Risk Artırıcı" else "#16a34a" for s in statuses]

    fig = go.Figure(
        go.Bar(
            x=scores,
            y=labels,
            orientation="h",
            marker_color=colors,
            text=[f"%{s:.1f}".replace(".", ",") for s in scores],
            textposition="auto",
            customdata=statuses,
            hovertemplate="<b>%{y}</b><br>Model Ağırlığı: %%{x:.2f}<br>Durum: %{customdata}<extra></extra>",
        )
    )
    fig.update_layout(
        title="Modelin Kararındaki Ana Risk Faktörleri",
        xaxis_title="XGBoost Özellik Önemi (%)",
        yaxis=dict(autorange="reversed", automargin=True),  # En yüksek önem puanı en üstte
        separators=",.",
        height=320,
        margin=dict(l=20, r=20, t=45, b=20),
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption(
        "🔴 Kırmızı: Ayrılma riskini artıran özellik | "
        "🟢 Yeşil: Müşteriyi elde tutan (güvenli) özellik"
    )


def render_simulation(client: ChurnApiClient) -> None:
    """Canlı Churn Simülasyonu (What-If) ekranını çizer."""
    st.header("Canlı Churn Simülasyonu (What-If Analizi)")
    st.caption(
        "Veritabanına kayıt yapmadan farklı müşteri profillerini deneyin; "
        "XGBoost modelinin canlı risk tahminini, risk faktörlerini ve bankacılık aksiyon önerisini görün."
    )

    if "sim_last_result" not in st.session_state:
        st.session_state["sim_last_result"] = None

    # Sol sütun giriş formu, sağ sütun canlı grafik ve öneri alanı
    form_col, result_col = st.columns([1.05, 1.35], gap="large")

    with form_col:
        with st.form("simulation_form"):
            st.subheader("Simülasyon Parametreleri")
            gender_tr = st.selectbox("Cinsiyet", options=["Erkek", "Kadın"])
            city = st.text_input("Şehir", value="İstanbul")
            age = st.slider("Yaş", min_value=18, max_value=100, value=42)
            credit_score = st.slider("Kredi Skoru", min_value=300, max_value=850, value=620)
            balance = st.number_input(
                "Hesap Bakiyesi (TL)",
                min_value=0.0,
                max_value=MAX_BALANCE,
                value=120000.0,
                step=5000.0,
            )
            tenure = st.slider("Çalışma Yılı", min_value=0, max_value=50, value=3)
            num_of_products = st.slider("Ürün Sayısı", min_value=1, max_value=10, value=3)
            estimated_salary = st.number_input(
                "Yıllık Maaş (TL)",
                min_value=0.0,
                max_value=MAX_ESTIMATED_SALARY,
                value=85000.0,
                step=5000.0,
            )
            is_active_member = st.checkbox("Aktif Hesap Kullanıcısı", value=False)

            submitted = st.form_submit_button("Churn Riskini Simüle Et", use_container_width=True)

        if submitted:
            payload = {
                "gender": TR_TO_GENDER.get(gender_tr, "Male"),
                "city": city,
                "age": int(age),
                "credit_score": int(credit_score),
                "balance": float(balance),
                "tenure": int(tenure),
                "num_of_products": int(num_of_products),
                "is_active_member": bool(is_active_member),
                "estimated_salary": float(estimated_salary),
            }
            with st.spinner("XGBoost canlı simülasyon çalıştırıyor..."):
                result = client.simulate_prediction(payload)

            if not result.ok or not result.data:
                st.session_state["sim_last_result"] = None
                handle_api_error(result)
            else:
                st.session_state["sim_last_result"] = result.data

    with result_col:
        sim_data = st.session_state.get("sim_last_result")
        if not sim_data:
            st.info(
                "Soldaki parametreleri ayarlayıp **Churn Riskini Simüle Et** butonuna basın."
            )
            return

        risk_pct = float(sim_data.get("risk_percentage", 0.0))
        threshold_used = float(sim_data.get("threshold_used", 0.65))
        threshold_pct = round(threshold_used * 100, 2)
        risk_level = sim_data.get("risk_level", "-")
        recommendation = sim_data.get("recommendation", "")

        # Üst özet metrikleri
        k1, k2, k3 = st.columns(3)
        with k1:
            st.metric("Risk Yüzdesi", format_percent_tr(risk_pct))
        with k2:
            st.metric("Risk Seviyesi", risk_level)
        with k3:
            st.metric("Model Karar Eşiği", format_percent_tr(threshold_pct))

        # 1. Hız Göstergesi (Gauge) Grafiği
        _render_gauge_chart(risk_pct, threshold_pct)

        # 2. Risk Seviyesine Göre Bankacı Aksiyon Önerisi
        if risk_level == "Yüksek Risk":
            st.error(recommendation)
        elif risk_level == "Orta Risk":
            st.warning(recommendation)
        else:
            st.success(recommendation)

        # 3. Risk Faktörleri Yatay Bar Grafiği
        _render_risk_factors_chart(sim_data.get("risk_factors", []))
