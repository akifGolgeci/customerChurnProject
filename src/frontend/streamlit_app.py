"""
2. Sağlık Kontrolü Sadece "Durumu Yenile" Deyince mi Yenileniyor?

Şu anki haliyle 3 durumda yenilenir:

1.Sayfayı ilk açtığında / tarayıcıyı yenilediğinde (F5).
2.Herhangi bir menüye, filtreye veya sayfa butonuna tıkladığında, son kontrolün üzerinden 15 saniye geçtiyse
  otomatik yenilenir (@st.cache_data(ttl=15)).
3.15 saniyeyi beklemeden anında bakmak için "Durumu Yenile" butonuna bastığında.



==============================================================================
STREAMLIT ANA GİRİŞ NOKTASI (frontend/streamlit_app.py)
==============================================================================
Uygulamayı başlatan ana dosyadır. Terminalde şu komutla çalıştırılır:
    .venv\\Scripts\\streamlit.exe run src\\frontend\\streamlit_app.py

Streamlit Nasıl Çalışır? (En Önemli Temel Kural)
- HTML/CSS/JS yazmadan sadece Python komutlarıyla web arayüzü üretir.
- Kullanıcı ekranda bir butona, menüye veya kutucuğa her tıkladığında Streamlit
  bu Python dosyasını YUKARIDAN AŞAĞIYA yeniden çalıştırır (buna "rerun" denir).

Sorumlulukları:
1. Sayfa ayarlarını (başlık, ikon, geniş ekran düzeni) belirlemek.
2. Sol menüyü (Sidebar) ve canlı Sistem Sağlığı (GET /api/health) panelini çizmek.
3. Seçilen menü sekmesine göre ilgili view fonksiyonunu çalıştırmak.
==============================================================================
"""

import sys                  # Python'ın modül arama yollarını (sys.path) düzenlemek için
from pathlib import Path    # İşletim sisteminden bağımsız dosya/klasör yolu işlemleri için

import streamlit as st      # Web arayüzü bileşenlerini (st.title, st.button vb.) sağlayan kütüphane

# ------------------------------------------------------------------------------
# PROJE KÖK DİZİNİ (sys.path) KORUMASI
# ------------------------------------------------------------------------------
# `streamlit run src/frontend/streamlit_app.py` çalıştırıldığında Python bazen
# sadece `src/frontend/` klasörünü arama yoluna ekler ve `from src.frontend...`
# satırında `ModuleNotFoundError: No module named 'src'` hatası verebilir.
# Path(__file__).resolve() -> bu dosyanın tam yolu (proje_ml_db/src/frontend/streamlit_app.py)
# .parent                  -> src/frontend/ klasörü
# .parent.parent           -> src/ klasörü
# .parent.parent.parent    -> proje_ml_db/ (proje kök dizini)
# Proje kökünü sys.path'in 0. sırasına ekleyerek importların her yerden çalışmasını sağlarız.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.frontend.api_client import ChurnApiClient
from src.frontend.views.lookup import render_lookup
from src.frontend.views.management import render_management
from src.frontend.views.overview import render_overview
from src.frontend.views.simulation import render_simulation

# ------------------------------------------------------------------------------
# STREAMLIT SAYFA YAPILANDIRMASI (İlk Çalışacak Görsel Komut)
# ------------------------------------------------------------------------------
# Önemli kural: st.set_page_config() diğer tüm `st.*` görsel komutlarından
# ÖNCE çağrılmalıdır, aksi halde Streamlit hata fırlatır.
st.set_page_config(
    page_title="Banka Churn Tahmin Sistemi",  # Tarayıcı sekmesinde görünen başlık
    page_icon="🏦",                           # Tarayıcı sekmesi ikonu (favicon)
    layout="wide",                            # "centered" (dar) yerine tam geniş ekran düzeni
    initial_sidebar_state="expanded",         # Sayfa açılışında sol menüyü açık başlat
)

# KPI (st.metric) kartlarındaki uzun yazıların "..." ile kesilmesini önleyen genel stil
st.markdown(
    """
    <style>
    [data-testid="stMetricValue"] {
        font-size: 1.55rem !important;
        white-space: normal !important;
        overflow-wrap: break-word !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ------------------------------------------------------------------------------
# PAYLAŞILAN API İSTEMCİSİ (@st.cache_resource)
# ------------------------------------------------------------------------------
# @st.cache_resource: Bağlantı havuzu veya HTTP istemcisi gibi "bellekte tek 1 kopya
# olarak tutulması gereken" nesneler için kullanılır. Her buton tıklamasında sıfırdan
# yeni requests.Session() açılmaz; aynı istemci nesnesi yeniden kullanılır.
@st.cache_resource
def get_api_client() -> ChurnApiClient:
    """Tüm ekranların ortak kullanacağı ChurnApiClient nesnesini üretir."""
    return ChurnApiClient()


def _fetch_health_status(base_url: str) -> dict:
    """
    Flask backend'deki GET /api/health endpoint'ini çağırır ve sonucu
    ekranın kolayca okuyabileceği sade bir Python sözlüğüne (dict) çevirir.
    """
    result = ChurnApiClient(base_url=base_url).get_health()
    return {
        "ok": result.ok,
        "status_code": result.status_code,
        "data": result.data,
        "error_message": result.error_message,
    }


# ------------------------------------------------------------------------------
# CANLI SİSTEM SAĞLIĞI PANELİ (@st.fragment)
# ------------------------------------------------------------------------------
# @st.fragment(run_every=15) Nedir?
# Normalde Streamlit'te bir yer güncellenince TÜM sayfa baştan çizilir.
# `@st.fragment` ile bu fonksiyonu sayfadan bağımsız küçük bir kutucuk haline getiririz.
# `run_every=15`: Sağdaki tabloya/forma hiç dokunmadan YALNIZCA bu sağlık kutusunu
# her 15 saniyede bir otomatik olarak arka planda yeniler.
@st.fragment(run_every=15)
def _render_health_panel(base_url: str) -> None:
    """4 bileşenin (Flask API, PostgreSQL, XGBoost, Redis) durumunu aynı anda gösterir."""
    health = _fetch_health_status(base_url)
    health_data = health.get("data")

    # Flask API cevap verdiyse (health_data geçerli bir sözlükse):
    if isinstance(health_data, dict):
        status = health_data.get("status", "UNKNOWN")
        summary = health_data.get("summary", "")

        # Duruma göre renkli bilgi kutusu seç:
        # st.success -> Yeşil kutu, st.warning -> Sarı kutu, st.error -> Kırmızı kutu
        if status == "UP":
            st.success(f"Durum: {status}")
        elif status == "DEGRADED":
            st.warning(f"Durum: {status}")
        else:
            st.error(f"Durum: {status}")

        # st.caption: Küçük, soluk alt açıklama yazısı basar
        if summary:
            st.caption(summary)

        # Backend'den gelen bileşen mesajlarını ve True/False durumlarını ayıkla
        components = health_data.get("components", {})
        components_ok = health_data.get("components_ok", {})

        db_ok = components_ok.get("postgresql")
        ml_ok = components_ok.get("xgboost_model")
        redis_ok = components_ok.get("redis_cache")

        # True -> Yeşil daire (🟢), False -> Kırmızı daire (🔴)
        db_icon = "🟢" if db_ok else "🔴"
        ml_icon = "🟢" if ml_ok else "🔴"
        # Redis kapalı olsa bile sistem PostgreSQL üzerinden çalışmaya devam ettiği için
        # kritik hata yerine sarı uyarı ikonu (🟡) gösteriyoruz
        redis_icon = "🟢" if redis_ok else "🟡"

        # st.markdown: Kalın yazı (**...**) ve emojileri alt alta düzgün formatta basar
        st.markdown(
            f"🟢 **Flask API:** Çalışıyor\n\n"
            f"{db_icon} **PostgreSQL:** {components.get('postgresql', 'Bilinmiyor')}\n\n"
            f"{ml_icon} **XGBoost Model:** {components.get('xgboost_model', 'Bilinmiyor')}\n\n"
            f"{redis_icon} **Redis Cache:** {components.get('redis_cache', 'Bilinmiyor')}"
        )
    else:
        # Flask kapalıysa veya zaman aşımına uğradıysa (HTTP status_code == 0):
        # Diğer 3 servisi Flask üzerinden sorgulayamadığımız için 4 satırı yine gösteririz
        st.error("Durum: API ERİŞİLEMİYOR")
        st.caption(
            health.get("error_message")
            or "Backend (app.py) çalışmıyor olabilir veya bağlantıya yanıt vermiyor."
        )
        st.markdown(
            "🔴 **Flask API:** Erişilemiyor\n\n"
            "⚪ **PostgreSQL:** Kontrol edilemedi (Flask API yanıt vermedi)\n\n"
            "⚪ **XGBoost Model:** Kontrol edilemedi (Flask API yanıt vermedi)\n\n"
            "⚪ **Redis Cache:** Kontrol edilemedi (Flask API yanıt vermedi)"
        )

    # st.button: Kullanıcı 15 saniyeyi beklemeden anında kontrol etmek isterse True döner
    # use_container_width=True -> Butonu bulunduğu sütunun/menünün tam genişliğine yayar
    if st.button("Durumu Yenile", use_container_width=True):
        # scope="fragment" -> Tüm sayfayı değil, SADECE bu sağlık panelini hemen yeniden çalıştırır
        st.rerun(scope="fragment")

    st.caption("15 saniyede bir otomatik yenilenir.")


def _render_sidebar(client: ChurnApiClient) -> str:
    """Sol menüyü (navigasyon + canlı sistem sağlığı) çizer ve seçilen sayfayı döner."""
    # `with st.sidebar:` bloğu içine yazılan tüm bileşenler ekranın sol paneline yerleşir
    with st.sidebar:
        st.title("🏦 Banka Churn Paneli")
        st.caption(f"API: `{client.base_url}`")

        # st.radio: Tek seferde yalnızca bir seçenek seçilebilen menü listesi oluşturur.
        # Kullanıcı hangisine tıklarsa `selected_page` değişkenine o metin atanır.
        selected_page = st.radio(
            "Menü",
            options=[
                "Müşteri Listesi",
                "Müşteri 360° & Tarihçe",
                "Müşteri Yönetimi (CRUD)",
                "Canlı Churn Simülasyonu",
            ],
            index=0,  # Varsayılan olarak 0. sıradaki ("Müşteri Listesi") seçili açılır
        )

        st.divider()                  # Görsel ayırıcı yatay çizgi çizer
        st.subheader("Sistem Sağlığı")
        _render_health_panel(client.base_url)

    return selected_page


def main() -> None:
    """Uygulama akışını yöneten ana fonksiyon (Sayfa Yönlendirici / Router)."""
    client = get_api_client()
    # Sol menüyü çiz ve kullanıcının seçtiği sayfa adını al
    selected_page = _render_sidebar(client)

    # Seçilen menüye göre sağ taraftaki ana ekranda ilgili sayfayı göster
    if selected_page == "Müşteri Listesi":
        render_overview(client)
    elif selected_page == "Müşteri 360° & Tarihçe":
        render_lookup(client)
    elif selected_page == "Müşteri Yönetimi (CRUD)":
        render_management(client)
    elif selected_page == "Canlı Churn Simülasyonu":
        render_simulation(client)


# Bu dosya Python tarafından doğrudan çalıştırıldığında main() fonksiyonunu başlatır
if __name__ == "__main__":
    main()
