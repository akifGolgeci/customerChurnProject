"""
==============================================================================
OTURUM VE YETKİ DURUMU YÖNETİMİ (src/frontend/auth_state.py)
==============================================================================
Streamlit'te birden fazla kullanıcı aynı anda tarayıcı sekmesi açabilir.
Eğer JWT token'ı `@st.cache_resource` içinde tutsaydık, `admin` giriş yaptığında
diğer sekmedeki `analyst` kullanıcısı da admin yetkisi görürdü (büyük açık!).

Bu yüzden JWT token ve kullanıcı bilgisi YALNIZCA `st.session_state` içinde,
her tarayıcı oturumuna özel olarak saklanır.
==============================================================================
"""

import base64
import json
import time
from typing import Any, Dict, Optional

import streamlit as st

from src.frontend.api_client import ApiResult, ChurnApiClient

# Çıkışta veya 401 zaman aşımında temizlenecek ekrana özel oturum anahtarları
_SESSION_DATA_KEYS = (
    "auth_token",
    "auth_user",
    "auth_api_client",
    "lookup_customer_data",
    "lookup_history_page",
    "lookup_rescore_msg",
    "mgmt_edit_customer",
    "sim_last_result",
    "overview_batch_msg",
    "overview_page",
)


def is_token_expired(
    token: Optional[str], now_ts: Optional[float] = None
) -> bool:
    """
    JWT payload'undaki `exp` zaman damgasını PyJWT bağımlılığı olmadan (stdlib base64)
    okuyarak oturum süresinin dolup dolmadığını kontrol eder.
    """
    if not token or not isinstance(token, str):
        return True
    parts = token.split(".")
    if len(parts) != 3:
        return True

    try:
        # Base64URL padding'ini 4'ün katına tamamla
        payload_b64 = parts[1] + ("=" * ((4 - len(parts[1]) % 4) % 4))
        payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        exp = float(payload.get("exp", 0))
    except (ValueError, TypeError, UnicodeDecodeError):
        return True

    current_ts = time.time() if now_ts is None else float(now_ts)
    return current_ts >= exp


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


def _persist_refreshed_token(new_token: str) -> None:
    """Backend'den gelen yenilenmiş JWT token'ı mevcut tarayıcı oturumuna kaydeder."""
    if st.session_state.get("auth_token"):
        st.session_state["auth_token"] = new_token


def get_session_api_client() -> ChurnApiClient:
    """
    Her tarayıcı oturumuna özel ChurnApiClient döndürür ve güncel JWT token'ı
    istemciye bağlar (`@st.cache_resource` yerine kullanılır).
    """
    client = st.session_state.get("auth_api_client")
    if not isinstance(client, ChurnApiClient):
        client = ChurnApiClient(on_token_refresh=_persist_refreshed_token)
        st.session_state["auth_api_client"] = client
    client.on_token_refresh = _persist_refreshed_token
    client.set_token(st.session_state.get("auth_token"))
    return client


def set_login_session(access_token: str, user: Dict[str, Any]) -> None:
    """Başarılı giriş sonrası token ve kullanıcı bilgisini oturum belleğine yazar."""
    st.session_state["auth_token"] = access_token
    st.session_state["auth_user"] = user
    st.session_state.pop("auth_notice", None)
    st.session_state.pop("auth_notice_type", None)
    get_session_api_client().set_token(access_token)


def clear_login_session(
    notice: Optional[str] = None, notice_type: str = "info"
) -> None:
    """Çıkışta veya 30 dakikalık token süresi dolduğunda oturumu temizler."""
    for key in _SESSION_DATA_KEYS:
        st.session_state.pop(key, None)

    if notice:
        st.session_state["auth_notice"] = notice
        st.session_state["auth_notice_type"] = notice_type


def enforce_session_timeout() -> bool:
    """
    Kullanıcı ekrana dokunmasa bile token `exp` süresi dolmuşsa oturumu temizler.
    Oturum temizlendiyse True döner (çağıran yer `st.rerun()` ile Login'e atabilir).
    """
    if not is_authenticated():
        return False
    if is_token_expired(st.session_state.get("auth_token")):
        clear_login_session(
            notice="Oturum süreniz (30 dk hareketsizlik veya 2 saat üst sınır) dolduğu için otomatik çıkış yapıldı.",
            notice_type="warning",
        )
        return True
    return False


def handle_api_error(result: ApiResult) -> None:
    """
    API hatalarını tek yerden yönetir:
    - HTTP 401 gelirse 30 dakikalık token süresi dolmuş veya geçersiz demektir;
      oturumu temizleyip otomatik Login ekranına döndürür.
    - Diğer hataları (`400`, `403`, `404`, `429` vb.) temiz Türkçe kutuda basar.
    """
    if result.status_code == 401:
        clear_login_session(
            notice="Oturum süreniz doldu veya token geçersiz. Lütfen tekrar giriş yapın.",
            notice_type="warning",
        )
        st.rerun()
        return

    st.error(result.format_error_markdown())
