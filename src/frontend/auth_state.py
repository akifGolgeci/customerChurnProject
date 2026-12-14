"""
==============================================================================
OTURUM VE YETKİ DURUMU YÖNETİMİ (src/frontend/auth_state.py)
==============================================================================
Streamlit'te birden fazla kullanıcı aynı anda tarayıcı sekmesi açabilir.
Eğer JWT token'ı `@st.cache_resource` içinde tutsaydık, `admin` giriş yaptığında
diğer sekmedeki `analyst` kullanıcısı da admin yetkisi görürdü (büyük açık!).

Bu yüzden Access Token (15 dk), Refresh Token (24 saat) ve kullanıcı bilgisi
YALNIZCA `st.session_state` içinde, her tarayıcı oturumuna özel olarak saklanır.
==============================================================================
"""

from typing import Any, Dict, Optional

import streamlit as st

from src.frontend.api_client import ApiResult, ChurnApiClient

# Çıkışta veya 401 token hatasında temizlenecek ekrana özel oturum anahtarları
_SESSION_DATA_KEYS = (
    "auth_token",
    "auth_refresh_token",
    "auth_user",
    "auth_api_client",
    "lookup_customer_data",
    "lookup_history_page",
    "lookup_history_limit_prev",
    "lookup_rescore_msg",
    "mgmt_edit_customer",
    "sim_last_result",
    "overview_batch_msg",
    "overview_page",
    "overview_filter_sig",
)


def is_authenticated() -> bool:
    """Kullanıcının aktif oturum token'ına sahip olup olmadığını döner."""
    return bool(st.session_state.get("auth_token")) and isinstance(
        st.session_state.get("auth_user"), dict
    )


def get_current_user() -> Optional[Dict[str, Any]]:
    """Oturumdaki kullanıcı sözlüğünü (`user_id`, `username`, `role`) döner."""
    user = st.session_state.get("auth_user")
    return user if isinstance(user, dict) else None


def is_admin() -> bool:
    """Aktif kullanıcının rolünün `admin` olup olmadığını kontrol eder."""
    user = get_current_user()
    return bool(user and user.get("role") == "admin")


def _persist_updated_tokens(access_token: str, refresh_token: str) -> None:
    """Refresh sonrası backend'den dönen yeni token çiftini mevcut oturuma kaydeder."""
    if st.session_state.get("auth_token"):
        st.session_state["auth_token"] = access_token
        st.session_state["auth_refresh_token"] = refresh_token


def get_session_api_client() -> ChurnApiClient:
    """
    Her tarayıcı oturumuna özel ChurnApiClient döndürür ve güncel Access + Refresh
    token çiftini istemciye bağlar (`@st.cache_resource` yerine kullanılır).
    """
    client = st.session_state.get("auth_api_client")
    if not isinstance(client, ChurnApiClient):
        client = ChurnApiClient(on_tokens_updated=_persist_updated_tokens)
        st.session_state["auth_api_client"] = client
    client.on_tokens_updated = _persist_updated_tokens
    client.set_tokens(
        st.session_state.get("auth_token"),
        st.session_state.get("auth_refresh_token"),
    )
    return client


def set_login_session(
    access_token: str,
    refresh_token: str,
    user: Dict[str, Any],
) -> None:
    """Başarılı giriş sonrası token çiftini ve kullanıcı bilgisini oturum belleğine yazar."""
    st.session_state["auth_token"] = access_token
    st.session_state["auth_refresh_token"] = refresh_token
    st.session_state["auth_user"] = user
    st.session_state.pop("auth_notice", None)
    st.session_state.pop("auth_notice_type", None)
    get_session_api_client().set_tokens(access_token, refresh_token)


def clear_login_session(
    notice: Optional[str] = None, notice_type: str = "info"
) -> None:
    """Çıkışta veya Refresh Token geçersiz olduğunda oturumu temizler."""
    for key in _SESSION_DATA_KEYS:
        st.session_state.pop(key, None)

    if notice:
        st.session_state["auth_notice"] = notice
        st.session_state["auth_notice_type"] = notice_type


def handle_api_error(result: ApiResult) -> None:
    """
    API hatalarını tek yerden yönetir:
    - Refresh Token denemesine rağmen HTTP 401 gelirse oturum süresi dolmuş veya
      token iptal edilmiş demektir; oturumu temizleyip Login ekranına döndürür.
    - Diğer hataları (`400`, `403`, `404`, `429` vb.) temiz Türkçe kutuda basar.
    """
    if result.status_code == 401:
        clear_login_session(
            notice="Oturum süreniz doldu veya yenileme belirteci geçersiz. Lütfen tekrar giriş yapın.",
            notice_type="warning",
        )
        st.rerun()
        return

    st.error(result.format_error_markdown())
