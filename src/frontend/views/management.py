"""
==============================================================================
3. EKRAN: MÜŞTERİ YÖNETİMİ - CRUD (src/frontend/views/management.py)
==============================================================================
Bu ekran müşteri yaşam döngüsündeki 3 temel yazma işlemini yönetir:
1. Yeni Müşteri Ekle     (POST /api/customers)     -> 3 tabloya ACID kayıt + İlk ML tahmini
2. Müşteri Güncelle      (PUT /api/customers/<id>) -> Güncelleme + Yeni ML tahmini + Cache silme
3. Müşteri Sil           (DELETE /api/customers/<id>) -> CASCADE silme + Cache silme

Yeni Öğreneceğimiz Streamlit Kavramları:
- `st.tabs([...])`: Tek sayfa içinde 3 ayrı alt sekme (Ekle / Güncelle / Sil) oluşturur.
- Özel `st.popover` + `@st.fragment` Türkçe takvim (`date_picker.py`): Gerçek ay günleri
  (31 Şubat imkansız), 10'lu yıl ızgarası (`◀ 1990 - 1999 ▶`) ve dinamik 18–100 yaş sınırı.
- `st.metric(..., delta=...)`: Güncelleme sonrası eski risk ile yeni risk arasındaki
  farkı yukarı/aşağı okla görsel olarak gösterir.
- `disabled=not confirm_delete`: Silme onayı işaretlenmeden silme butonunu kilitler.
==============================================================================
"""

from datetime import date

import streamlit as st

from src.frontend.api_client import ChurnApiClient
from src.frontend.auth_state import handle_api_error, is_admin
from src.frontend.date_picker import render_turkish_date_picker
from src.frontend.formatters import (
    MAX_BALANCE,
    MAX_ESTIMATED_SALARY,
    TR_TO_GENDER,
    format_gender,
    format_percent_tr,
)


def _render_create_tab(client: ChurnApiClient) -> None:
    """Alt Sekme 1: Yeni müşteri ekleme (POST /api/customers)."""
    st.subheader("Yeni Müşteri Kaydı")
    st.caption(
        "Müşteri bilgileri PostgreSQL'e ACID transaction ile kaydedilir ve "
        "aynı anda XGBoost modeli tarafından ilk churn tahmini üretilir."
    )

    # `st.container(border=True)` formu görsel olarak çerçeveler ve içindeki
    # `@st.fragment` takvim popover butonlarının doğrudan alanların arasında
    # (Cinsiyet'in hemen üstünde) çalışabilmesini sağlar.
    with st.container(border=True):
        left_col, right_col = st.columns(2)

        with left_col:
            tc_no = st.text_input(
                "T.C. Kimlik No (11 hane)",
                placeholder="Örn: 48291038472",
                key="create_tc_no",
            )
            first_name = st.text_input("Ad", placeholder="Örn: Ahmet", key="create_first_name")
            last_name = st.text_input("Soyad", placeholder="Örn: Yılmaz", key="create_last_name")
            render_turkish_date_picker(
                label="Doğum Tarihi (18 - 100 yaş)",
                key_prefix="create_dob",
                default_date=date(1990, 5, 15),
            )
            gender_tr = st.selectbox(
                "Cinsiyet", options=["Erkek", "Kadın"], key="create_gender"
            )
            city = st.text_input("Şehir", value="İstanbul", key="create_city")

        with right_col:
            credit_score = st.number_input(
                "Kredi Skoru (300 - 850)",
                min_value=300,
                max_value=850,
                value=650,
                step=1,
                key="create_credit_score",
            )
            balance = st.number_input(
                "Hesap Bakiyesi (TL)",
                min_value=0.0,
                max_value=MAX_BALANCE,
                value=50000.0,
                step=1000.0,
                key="create_balance",
            )
            tenure = st.number_input(
                "Çalışma Yılı (0 - 50)",
                min_value=0,
                max_value=50,
                value=2,
                step=1,
                key="create_tenure",
            )
            num_of_products = st.number_input(
                "Ürün Sayısı (1 - 10)",
                min_value=1,
                max_value=10,
                value=1,
                step=1,
                key="create_num_of_products",
            )
            estimated_salary = st.number_input(
                "Yıllık Maaş (TL)",
                min_value=0.0,
                max_value=MAX_ESTIMATED_SALARY,
                value=60000.0,
                step=1000.0,
                key="create_estimated_salary",
            )
            has_credit_card = st.checkbox("Kredi Kartı Var", value=True, key="create_has_cc")
            is_active_member = st.checkbox("Aktif Üye", value=True, key="create_is_active")

        submitted = st.button(
            "Müşteriyi Kaydet ve Tahmin Üret",
            key="create_customer_submit_btn",
            use_container_width=True,
        )

    if submitted:
        dob = st.session_state.get("create_dob_value", date(1990, 5, 15))

        # API kontratına uygun sözlük hazırla (Erkek/Kadın -> Male/Female, tarih -> GG-AA-YYYY)
        payload = {
            "tc_no": tc_no,
            "first_name": first_name,
            "last_name": last_name,
            "gender": TR_TO_GENDER.get(gender_tr, "Male"),
            "date_of_birth": dob.strftime("%d-%m-%Y"),
            "city": city,
            "credit_score": int(credit_score),
            "balance": float(balance),
            "tenure": int(tenure),
            "num_of_products": int(num_of_products),
            "has_credit_card": bool(has_credit_card),
            "is_active_member": bool(is_active_member),
            "estimated_salary": float(estimated_salary),
        }

        with st.spinner("Müşteri kaydediliyor ve XGBoost tahmini hesaplanıyor..."):
            result = client.create_customer(payload)

        if not result.ok or not result.data:
            # Backend'den gelen çoklu DTO hatalarını (ErrorResponseDTO.errors) madde madde bas
            handle_api_error(result)
            return

        customer = result.data.get("customer", {})
        latest = customer.get("latest_prediction") or {}

        st.success(result.data.get("message", "Müşteri başarıyla oluşturuldu."))
        k1, k2, k3 = st.columns(3)
        with k1:
            st.metric("Yeni Müşteri ID", customer.get("customer_id", "-"))
        with k2:
            st.metric("İlk Churn Riski", format_percent_tr(latest.get("risk_percentage")))
        with k3:
            st.metric("Risk Seviyesi", latest.get("risk_level", "-"))


def _render_update_tab(client: ChurnApiClient) -> None:
    """Alt Sekme 2: Müşteri güncelleme (PUT /api/customers/<id>)."""
    st.subheader("Müşteri Bilgilerini Güncelle")
    st.caption(
        "Önce Müşteri ID veya T.C. Kimlik Numarası ile mevcut müşteriyi getirin. Güncelleme yaptığınızda yalnızca bu "
        "müşteri için XGBoost yeniden çalışır, tarihçeye yeni satır eklenir ve Redis önbelleği silinir."
    )

    # Düzenlenecek müşteriyi session_state'te tutuyoruz; böylece 2. form gönderildiğinde
    # 1. formdan gelen müşteri bilgisi kaybolmaz!
    if "mgmt_edit_customer" not in st.session_state:
        st.session_state["mgmt_edit_customer"] = None

    search_type = st.radio(
        "Arama Yöntemi",
        options=["Müşteri ID", "T.C. Kimlik No"],
        horizontal=True,
        key="update_search_type",
    )

    with st.form("load_update_customer_form"):
        if search_type == "Müşteri ID":
            target_id = st.number_input(
                "Güncellenecek Müşteri ID",
                min_value=1,
                value=1,
                step=1,
                key="update_target_id",
            )
            target_tc = ""
        else:
            target_tc = st.text_input(
                "Güncellenecek T.C. Kimlik No (11 hane)",
                placeholder="Örn: 48291038472",
                max_chars=11,
                key="update_target_tc",
            )
            target_id = 0
        load_clicked = st.form_submit_button("Mevcut Bilgileri Getir", use_container_width=True)

    if load_clicked:
        if search_type == "Müşteri ID":
            with st.spinner("Müşteri bilgileri yükleniyor..."):
                lookup_result = client.lookup_customer(customer_id=int(target_id))
        else:
            cleaned_tc = target_tc.strip()
            if not cleaned_tc:
                st.warning("Lütfen aramak için 11 haneli T.C. Kimlik No girin.")
                return
            with st.spinner("Müşteri bilgileri yükleniyor..."):
                lookup_result = client.lookup_customer(tc_no=cleaned_tc)
        if not lookup_result.ok or not lookup_result.data:
            st.session_state["mgmt_edit_customer"] = None
            handle_api_error(lookup_result)
            return
        st.session_state["mgmt_edit_customer"] = lookup_result.data

    customer = st.session_state.get("mgmt_edit_customer")
    if not customer:
        st.info("Düzenlemek için yukarıdan bir Müşteri ID veya T.C. Kimlik No ile müşteri getiriniz.")
        return

    customer_id = int(customer["customer_id"])
    full_name = f"{customer.get('first_name', '')} {customer.get('last_name', '')}".strip()
    old_latest = customer.get("latest_prediction") or {}
    old_risk = old_latest.get("risk_percentage")

    st.info(
        f"**Seçili Müşteri:** {full_name} (ID: {customer_id}, "
        f"T.C.: {customer.get('tc_no', '-')}, "
        f"Cinsiyet: {format_gender(customer.get('gender'))}) | "
        f"**Mevcut Risk:** {format_percent_tr(old_risk)}"
    )

    # key içinde customer_id kullanıyoruz ki farklı bir müşteri yüklendiğinde
    # form kutucukları eski müşterinin değerlerini göstermesin, taze değerlerle dolsun.
    with st.form(f"update_customer_form_{customer_id}"):
        left_col, right_col = st.columns(2)

        with left_col:
            city = st.text_input("Şehir", value=str(customer.get("city", "İstanbul")))
            credit_score = st.number_input(
                "Kredi Skoru (300 - 850)",
                min_value=300,
                max_value=850,
                value=int(customer.get("credit_score", 600)),
                step=1,
            )
            balance = st.number_input(
                "Hesap Bakiyesi (TL)",
                min_value=0.0,
                max_value=MAX_BALANCE,
                value=min(float(customer.get("balance", 0.0)), MAX_BALANCE),
                step=1000.0,
            )
            tenure = st.number_input(
                "Çalışma Yılı (0 - 50)",
                min_value=0,
                max_value=50,
                value=int(customer.get("tenure", 0)),
                step=1,
            )

        with right_col:
            num_of_products = st.number_input(
                "Ürün Sayısı (1 - 10)",
                min_value=1,
                max_value=10,
                value=int(customer.get("num_of_products", 1)),
                step=1,
            )
            estimated_salary = st.number_input(
                "Yıllık Maaş (TL)",
                min_value=0.0,
                max_value=MAX_ESTIMATED_SALARY,
                value=min(float(customer.get("estimated_salary", 0.0)), MAX_ESTIMATED_SALARY),
                step=1000.0,
            )
            has_credit_card = st.checkbox(
                "Kredi Kartı Var",
                value=bool(customer.get("has_credit_card", False)),
            )
            is_active_member = st.checkbox(
                "Aktif Üye",
                value=bool(customer.get("is_active_member", True)),
            )

        update_clicked = st.form_submit_button("Güncelle ve Riski Yeniden Hesapla", use_container_width=True)

    if update_clicked:
        payload = {
            "city": city,
            "credit_score": int(credit_score),
            "balance": float(balance),
            "tenure": int(tenure),
            "num_of_products": int(num_of_products),
            "estimated_salary": float(estimated_salary),
            "has_credit_card": bool(has_credit_card),
            "is_active_member": bool(is_active_member),
        }

        with st.spinner("Güncelleniyor ve yeni churn tahmini hesaplanıyor..."):
            update_result = client.update_customer(customer_id, payload)

        if not update_result.ok or not update_result.data:
            handle_api_error(update_result)
            return

        updated_customer = update_result.data.get("customer", {})
        new_latest = updated_customer.get("latest_prediction") or {}
        new_risk = new_latest.get("risk_percentage")

        # Oturum belleğini de yeni verilerle tazele
        st.session_state["mgmt_edit_customer"] = updated_customer

        st.success(
            f"{update_result.data.get('message', 'Müşteri güncellendi.')} "
            "(Redis önbelleği temizlendi ve tahmin tarihçesine yeni kayıt eklendi.)"
        )

        m1, m2, m3 = st.columns(3)
        with m1:
            st.metric("Önceki Risk", format_percent_tr(old_risk))
        with m2:
            delta_str = None
            if old_risk is not None and new_risk is not None:
                diff = float(new_risk) - float(old_risk)
                delta_str = f"{diff:+.2f} puan".replace(".", ",")
            st.metric("Yeni Risk", format_percent_tr(new_risk), delta=delta_str, delta_color="inverse")
        with m3:
            st.metric("Yeni Risk Seviyesi", new_latest.get("risk_level", "-"))


def _render_delete_tab(client: ChurnApiClient) -> None:
    """Alt Sekme 3: Müşteri silme (DELETE /api/customers/<id>)."""
    st.subheader("Müşteri Kaydını Sil")
    st.warning(
        "Dikkat: Bu işlem geri alınamaz! Müşteri silindiğinde bağlı hesap kaydı ve "
        "tüm geçmiş tahminleri PostgreSQL CASCADE kuralıyla silinir, Redis önbelleği temizlenir."
    )

    delete_type = st.radio(
        "Silme Yöntemi",
        options=["Müşteri ID", "T.C. Kimlik No"],
        horizontal=True,
        key="delete_search_type",
    )

    if delete_type == "Müşteri ID":
        delete_id = st.number_input(
            "Silinecek Müşteri ID",
            min_value=1,
            value=1,
            step=1,
            key="delete_target_id",
        )
        delete_tc = ""
    else:
        delete_tc = st.text_input(
            "Silinecek T.C. Kimlik No (11 hane)",
            placeholder="Örn: 48291038472",
            max_chars=11,
            key="delete_target_tc",
        )
        delete_id = 0

    # Yanlışlıkla tek tıkla veri silinmesini önlemek için güvenlik onay kutucuğu
    confirm_delete = st.checkbox(
        "Bu müşteriyi kalıcı olarak silmeyi onaylıyorum",
        key="delete_confirm_checkbox",
    )

    if st.button(
        "Müşteriyi Kalıcı Olarak Sil",
        type="primary",
        disabled=not confirm_delete,
        use_container_width=True,
    ):
        if delete_type == "Müşteri ID":
            target_id = int(delete_id)
        else:
            cleaned_tc = delete_tc.strip()
            if not cleaned_tc:
                st.warning("Lütfen silmek için 11 haneli T.C. Kimlik No girin.")
                return
            with st.spinner("T.C. Kimlik No ile müşteri doğrulanıyor..."):
                lookup_result = client.lookup_customer(tc_no=cleaned_tc)
            if not lookup_result.ok or not lookup_result.data:
                handle_api_error(lookup_result)
                return
            target_id = int(lookup_result.data["customer_id"])

        with st.spinner("Müşteri siliniyor..."):
            result = client.delete_customer(target_id)

        if not result.ok or not result.data:
            handle_api_error(result)
            return

        # Eğer güncelleme veya Müşteri 360 sekmesinde bu müşteri açıksa onları da temizle
        editing = st.session_state.get("mgmt_edit_customer")
        if isinstance(editing, dict) and editing.get("customer_id") == target_id:
            st.session_state["mgmt_edit_customer"] = None
        looked_up = st.session_state.get("lookup_customer_data")
        if isinstance(looked_up, dict) and looked_up.get("customer_id") == target_id:
            st.session_state["lookup_customer_data"] = None

        st.success(
            f"{result.data.get('message', 'Müşteri silindi.')} "
            f"(Silinen ID: {result.data.get('deleted_customer_id')}, T.C.: {result.data.get('tc_no')})"
        )


def render_management(client: ChurnApiClient) -> None:
    """3 alt sekmeli Müşteri Yönetimi (CRUD) ekranını çizer."""
    if not is_admin():
        st.error("Bu ekran yalnızca admin yetkisine sahip kullanıcılar içindir.")
        return

    st.header("Müşteri Yönetimi (CRUD)")
    st.caption(
        "Yeni müşteri ekleyin, mevcut müşteri bilgilerini güncelleyerek risk değişimini "
        "anında görün veya müşteri kaydını silin."
    )

    tab_create, tab_update, tab_delete = st.tabs([
        "➕ Yeni Müşteri Ekle",
        "✏️ Müşteri Güncelle",
        "🗑️ Müşteri Sil",
    ])

    with tab_create:
        _render_create_tab(client)
    with tab_update:
        _render_update_tab(client)
    with tab_delete:
        _render_delete_tab(client)
