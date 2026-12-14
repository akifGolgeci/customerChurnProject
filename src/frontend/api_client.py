"""
==============================================================================
MERKEZİ FLASK API İSTEMCİSİ (src/frontend/api_client.py)
==============================================================================
Streamlit ekranlarının Flask REST API ile konuşmasını sağlayan tek kapıdır.

Neden ayrı bir istemci dosyası yazdık?
1. Sıfır doğrudan DB/ML bağımlılığı: Frontend katmanı asla `src/` modüllerini,
   PostgreSQL'i veya Redis'i doğrudan import etmez; yalnızca HTTP (requests) ile
   `API_BASE_URL` adresine istek atar. Böylece Docker'da ayrı bir konteyner
   olarak bağımsız çalışabilir.
2. Tek noktadan hata yönetimi: API kapalıysa, zaman aşımına uğrarsa veya
   backend'den `ErrorResponseDTO` formatında çoklu alan hatası dönerse, arayüz
   çökmeden kullanıcıya anlaşılır Türkçe mesajlar üretilir.
3. Tekrarı önleme: 13 farklı endpoint tek bir sınıfta toplanır; view dosyaları
   URL, header veya timeout detaylarıyla uğraşmaz.
==============================================================================
"""

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import requests
from dotenv import load_dotenv

# ------------------------------------------------------------------------------
# ORTAM DEĞİŞKENLERİ (Environment Variables) YÜKLEME
# ------------------------------------------------------------------------------
# load_dotenv(): Proje kök dizinindeki .env dosyasını okur ve içindeki değerleri
# Python'ın ortam değişkenlerine (os.environ) yükler.
load_dotenv()

# os.getenv("API_BASE_URL", ...): .env dosyasında veya Docker ortamında tanımlı
# adresi alır; eğer tanımlanmamışsa varsayılan olarak http://localhost:5000 kullanır.
# .rstrip("/"): Adresin sonunda fazladan "/" varsa siler (ör. "http://localhost:5000/"
# -> "http://localhost:5000"). Böylece sonuna "/api/health" eklerken "//api/health"
# gibi bozuk bir URL oluşmasını önleriz.
DEFAULT_API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:5000").rstrip("/")


# Backend DTO alan adlarını arayüzde kullanıcıya Türkçe göstermek için eşleme tablosu
FIELD_LABELS_TR: Dict[str, str] = {
    "tc_no": "T.C. Kimlik No",
    "first_name": "Ad",
    "last_name": "Soyad",
    "gender": "Cinsiyet",
    "date_of_birth": "Doğum Tarihi",
    "city": "Şehir",
    "credit_score": "Kredi Skoru",
    "balance": "Hesap Bakiyesi",
    "tenure": "Çalışma Yılı",
    "num_of_products": "Ürün Sayısı",
    "has_credit_card": "Kredi Kartı",
    "is_active_member": "Aktif Üye",
    "estimated_salary": "Yıllık Maaş",
    "age": "Yaş",
    "page": "Sayfa",
    "limit": "Sayfa Limiti",
    "min_risk": "Minimum Risk",
    "max_risk": "Maksimum Risk",
    "risk_level": "Risk Seviyesi",
    "body": "Genel",
    "username": "Kullanıcı Adı",
    "password": "Şifre",
    "refresh_token": "Yenileme Belirteci",
}


# @dataclass: Sadece veri tutan sınıflarda __init__, __repr__ gibi tekrar eden
# metotları Python'ın otomatik üretmesini sağlayan dekoratördür.
@dataclass
class ApiResult:
    """
    Her API çağrısından dönen standart sonuç kutusu.

    Ekranlar her seferinde HTTP status kodu veya ham JSON ayrıştırmak yerine
    `result.ok` değerine bakar:
    - True ise `result.data` içindeki sözlüğü kullanır.
    - False ise `result.format_error_markdown()` ile hatayı ekrana basar.
    """

    ok: bool                                    # İstek başarılı mı? (HTTP 2xx -> True, diğerleri -> False)
    status_code: int                            # HTTP durum kodu (200, 400, 404 vb.; bağlantı/timeout hatasında 0)
    data: Optional[Dict[str, Any]] = None       # API'den gelen JSON gövdesi (başarılıysa veri, 503 health gibi durumda bile olabilir)
    error_message: Optional[str] = None         # Kullanıcıya gösterilecek ana hata özeti

    # field(default_factory=list): Python'da varsayılan değer olarak doğrudan `= []`
    # yazmak tehlikelidir çünkü tüm nesneler aynı listeyi paylaşır.
    # default_factory=list her yeni ApiResult nesnesi için sıfırdan boş liste üretir.
    field_errors: List[Dict[str, str]] = field(default_factory=list)

    def format_error_markdown(self) -> str:
        """
        Backend'in ErrorResponseDTO formatındaki genel hata mesajını ve varsa
        `errors` listesindeki alan bazlı hataları Streamlit'te okunabilir Markdown
        maddelerine çevirir.
        """
        # Ekrana basılacak satırları sırayla bu listede biriktireceğiz
        lines: List[str] = []

        # İlk satıra kalın (bold) genel hata mesajını koy
        if self.error_message:
            lines.append(f"**{self.error_message}**")
        else:
            lines.append("**Beklenmeyen bir API hatası oluştu.**")

        # Eğer backend birden fazla alan hatası (ErrorResponseDTO.errors) gönderdiyse
        # her birini alt alta `- Alan Adı: hata mesajı` şeklinde Türkçe madde yap
        if self.field_errors:
            for item in self.field_errors:
                if isinstance(item, dict):
                    raw_field = str(item.get("field", "alan"))
                    field_label = FIELD_LABELS_TR.get(raw_field, raw_field)
                    msg = str(item.get("message", "Geçersiz değer"))
                    # Pydantic v2'nin otomatik eklediği "Value error, " ön ekini temizle
                    if msg.startswith("Value error, "):
                        msg = msg[len("Value error, "):]
                    lines.append(f"- **{field_label}:** {msg}")
                else:
                    # Beklenmedik düz metin gelirse de çökmeden satıra ekle
                    lines.append(f"- {item}")

        # Listedeki tüm satırları yeni satır (\n) ile birleştirip tek metin döndür
        return "\n".join(lines)


class ChurnApiClient:
    """Flask REST API'deki 15 endpoint'i saran merkezi HTTP istemcisi."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: float = 10.0,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        on_tokens_updated: Optional[Callable[[str, str, int], None]] = None,
    ) -> None:
        # Dışarıdan özel bir adres verilmezse .env'den okunan DEFAULT_API_BASE_URL kullanılır
        self.base_url = (base_url or DEFAULT_API_BASE_URL).rstrip("/")
        # Sunucu yanıt vermezse sonsuza kadar beklememek için varsayılan 10 sn sınır
        self.timeout = timeout
        # Oturum açan kullanıcının 15 dk Access Token ve 24 saat Refresh Token çifti
        self.access_token = access_token
        self.refresh_token = refresh_token
        # Refresh sonrası taze token çiftini (ör. st.session_state'e) yazacak geri çağırım
        self.on_tokens_updated = on_tokens_updated
        # requests.Session(): Her istekte sıfırdan TCP bağlantısı açıp kapatmak yerine
        # açık bağlantıyı tekrar kullanarak (Keep-Alive) sayfa geçişlerini hızlandırır.
        self.session = requests.Session()

    def set_tokens(
        self, access_token: Optional[str], refresh_token: Optional[str] = None
    ) -> None:
        """Giriş veya yenileme sonrası alınan Access ve Refresh Token'ı istemciye bağlar."""
        self.access_token = access_token
        self.refresh_token = refresh_token

    def clear_tokens(self) -> None:
        """Çıkış yapıldığında veya oturum süresi dolduğunda token çiftini temizler."""
        self.access_token = None
        self.refresh_token = None

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        include_auth: bool = True,
        _allow_refresh: bool = True,
    ) -> ApiResult:
        """
        Tüm HTTP isteklerini gönderen ortak yardımcı metod.
        Bağlantı hatalarını, zaman aşımını ve backend ErrorResponseDTO yanıtlarını
        tek yerden yakalar.
        """
        # Örn: "http://localhost:5000" + "/api/customers" -> "http://localhost:5000/api/customers"
        url = f"{self.base_url}{path}"
        # Metoda özel bir timeout verilmişse onu kullan (ör. health için 5 sn), yoksa 10 sn
        request_timeout = timeout if timeout is not None else self.timeout

        # URL query parametrelerinde değeri `None` olan alanları temizliyoruz.
        # Örn: Kullanıcı `min_risk` seçmediyse URL'ye `?min_risk=None` gitmesini engeller,
        # sadece dolu olan parametreleri gönderir.
        cleaned_params = (
            {k: v for k, v in params.items() if v is not None}
            if params is not None
            else None
        )

        # Token varsa ve istek auth gerektiriyorsa HTTP Authorization başlığını ekle
        headers: Optional[Dict[str, str]] = None
        if include_auth and self.access_token:
            headers = {"Authorization": f"Bearer {self.access_token}"}

        # Ağ/sunucu seviyesindeki 3 farklı hatayı birbirinden ayırarak yakalıyoruz:
        try:
            response = self.session.request(
                method=method,
                url=url,
                params=cleaned_params,
                json=json_body,
                headers=headers,
                timeout=request_timeout,
            )
        except requests.exceptions.ConnectionError:
            # Sunucu hiç kapalıysa veya port dinlenmiyorsa buraya düşer (örn. app.py açılmamış)
            return ApiResult(
                ok=False,
                status_code=0,
                error_message=(
                    "Flask API sunucusuna bağlanılamadı. "
                    "Backend'in (app.py) çalıştığından emin olun."
                ),
            )
        except requests.exceptions.Timeout:
            # Sunucu açık ama belirlenen sürede (örn. 10 sn) cevap veremediyse buraya düşer
            return ApiResult(
                ok=False,
                status_code=0,
                error_message=(
                    "API sunucusu zaman aşımına uğradı. "
                    "Lütfen bağlantıyı ve servisleri kontrol edin."
                ),
            )
        except requests.exceptions.RequestException as exc:
            # Yukarıdakiler dışındaki diğer tüm requests/ağ hataları için genel güvenlik ağı
            return ApiResult(
                ok=False,
                status_code=0,
                error_message=f"İstek sırasında ağ hatası oluştu: {exc}",
            )

        # 15 dakikalık Access Token süresi dolduysa (401) ve elimizde Refresh Token varsa,
        # sessizce `/api/auth/refresh` çağırıp token çiftini yenile ve asıl isteği 1 kez tekrarla.
        if (
            response.status_code == 401
            and include_auth
            and _allow_refresh
            and self.refresh_token
        ):
            refresh_res = self.refresh_session(self.refresh_token)
            if (
                refresh_res.ok
                and isinstance(refresh_res.data, dict)
                and refresh_res.data.get("access_token")
                and refresh_res.data.get("refresh_token")
            ):
                new_access = str(refresh_res.data["access_token"])
                new_refresh = str(refresh_res.data["refresh_token"])
                refresh_minutes = int(
                    refresh_res.data.get("refresh_expires_in_minutes", 1440)
                )
                self.set_tokens(new_access, new_refresh)
                if self.on_tokens_updated is not None:
                    self.on_tokens_updated(new_access, new_refresh, refresh_minutes)
                return self._request(
                    method=method,
                    path=path,
                    params=params,
                    json_body=json_body,
                    timeout=timeout,
                    include_auth=include_auth,
                    _allow_refresh=False,
                )
            if refresh_res.status_code == 401:
                self.clear_tokens()
            return refresh_res

        # Sunucudan cevap geldi; gövdeyi JSON olarak çözmeyi dene.
        # Eğer sunucu JSON yerine düz HTML hata sayfası dönerse ValueError yakalanır
        # ve arayüz çökmez.
        payload: Optional[Any] = None
        try:
            payload = response.json()
        except ValueError:
            payload = None

        # Gelen JSON geçerli bir sözlük (dict) ise al, değilse None bırak
        payload_dict = payload if isinstance(payload, dict) else None

        # HTTP 200-299 arası (200 OK, 201 Created vb.) -> İşlem başarılı!
        if 200 <= response.status_code < 300:
            return ApiResult(
                ok=True,
                status_code=response.status_code,
                data=payload_dict,
            )

        # HTTP 400, 404, 409, 500, 503 gibi hata durumları:
        # Backend'deki Global Exception Handler'ın döndürdüğü ErrorResponseDTO
        # (`message` ve `errors` listesi) alanlarını ayıklıyoruz.
        # Önemli not: `/api/health` 503 döndüğünde bile `components` sözlüğünü gövdede
        # gönderdiği için `data=payload_dict` bilgisini kaybetmeyip saklıyoruz.
        error_message = (
            payload_dict.get("message")
            if payload_dict and payload_dict.get("message")
            else f"API isteği başarısız oldu (HTTP {response.status_code})."
        )
        raw_errors = payload_dict.get("errors") if payload_dict else None
        field_errors = raw_errors if isinstance(raw_errors, list) else []

        return ApiResult(
            ok=False,
            status_code=response.status_code,
            data=payload_dict,
            error_message=error_message,
            field_errors=field_errors,
        )

    # --------------------------------------------------------------------------
    # 15 Flask Endpoint Metodu
    # --------------------------------------------------------------------------
    # Aşağıdaki her metod, backend'deki controller route'larına birebir karşılık
    # gelir. Ekranlar URL stringlerini bilmek zorunda kalmaz.

    def get_health(self) -> ApiResult:
        """1. GET /api/health -> PostgreSQL, XGBoost ve Redis sağlık kontrolü (8 sn timeout)."""
        # Halka açık endpoint olduğu için Authorization başlığı gönderilmez
        return self._request("GET", "/api/health", timeout=8.0, include_auth=False)

    def lookup_customer(
        self,
        tc_no: Optional[str] = None,
        customer_id: Optional[int] = None,
    ) -> ApiResult:
        """2. GET /api/customers/lookup -> T.C. No veya ID ile tekil müşteri + Redis/DB kaynak bilgisi."""
        # Sadece dolu verilen parametre URL'ye eklenir (diğeri None olduğu için temizlenir)
        return self._request(
            "GET",
            "/api/customers/lookup",
            params={"tc_no": tc_no, "customer_id": customer_id},
        )

    def get_customer_history(
        self, customer_id: int, page: int = 1, limit: int = 10
    ) -> ApiResult:
        """3. GET /api/customers/<id>/history -> Müşterinin sayfalanmış tahmin tarihçesi."""
        return self._request(
            "GET",
            f"/api/customers/{customer_id}/history",
            params={"page": page, "limit": limit},
        )

    def get_risky_customers(self, page: int = 1, limit: int = 50) -> ApiResult:
        """4. GET /api/customers/risky -> Model eşiği üzerindeki riskli müşteriler (sayfalamalı)."""
        return self._request(
            "GET",
            "/api/customers/risky",
            params={"page": page, "limit": limit},
        )

    def get_all_customers(
        self,
        page: int = 1,
        limit: int = 50,
        min_risk: Optional[float] = None,
        max_risk: Optional[float] = None,
        risk_level: Optional[str] = None,
    ) -> ApiResult:
        """5. GET /api/customers -> Sayfalanmış tüm müşteriler (+ risk seviyesi ve risk aralığı filtresi)."""
        return self._request(
            "GET",
            "/api/customers",
            params={
                "page": page,
                "limit": limit,
                "min_risk": min_risk,
                "max_risk": max_risk,
                "risk_level": risk_level,
            },
        )

    def create_customer(self, payload: Dict[str, Any]) -> ApiResult:
        """6. POST /api/customers -> Yeni müşteri ekler, ACID ile DB'ye yazar ve ilk ML tahminini üretir."""
        return self._request("POST", "/api/customers", json_body=payload)

    def update_customer(self, customer_id: int, payload: Dict[str, Any]) -> ApiResult:
        """7. PUT /api/customers/<id> -> Müşteriyi günceller, yeni tahmin üretir ve Redis cache'i temizler."""
        return self._request("PUT", f"/api/customers/{customer_id}", json_body=payload)

    def delete_customer(self, customer_id: int) -> ApiResult:
        """8. DELETE /api/customers/<id> -> Müşteriyi (CASCADE) siler ve Redis cache'i temizler."""
        return self._request("DELETE", f"/api/customers/{customer_id}")

    def simulate_prediction(self, payload: Dict[str, Any]) -> ApiResult:
        """9. POST /api/predict -> DB'ye kaydetmeden canlı What-If churn simülasyonu yapar."""
        return self._request("POST", "/api/predict", json_body=payload)

    def rescore_customer(self, customer_id: int) -> ApiResult:
        """10. POST /api/customers/<id>/predict -> Tekil müşteriyi güncel verisiyle yeniden skorlar."""
        return self._request("POST", f"/api/customers/{customer_id}/predict")

    def rescore_all_customers(self) -> ApiResult:
        """11. POST /api/customers/predict-all -> Tüm müşterileri toplu olarak yeniden skorlar (30 sn timeout)."""
        return self._request("POST", "/api/customers/predict-all", timeout=30.0)

    def login(self, username: str, password: str) -> ApiResult:
        """12. POST /api/auth/login -> Kullanıcı adı ve şifre ile Access + Refresh Token alır."""
        return self._request(
            "POST",
            "/api/auth/login",
            json_body={"username": username, "password": password},
            include_auth=False,
            _allow_refresh=False,
        )

    def refresh_session(self, refresh_token: Optional[str] = None) -> ApiResult:
        """13. POST /api/auth/refresh -> Refresh Token ile yeni Access + Refresh Token çifti alır."""
        token = refresh_token if refresh_token is not None else self.refresh_token
        if not token:
            return ApiResult(
                ok=False,
                status_code=401,
                error_message="Yenileme belirteci bulunamadı.",
            )
        return self._request(
            "POST",
            "/api/auth/refresh",
            json_body={"refresh_token": token},
            include_auth=False,
            _allow_refresh=False,
        )

    def logout(self, refresh_token: Optional[str] = None) -> ApiResult:
        """14. POST /api/auth/logout -> Sunucu tarafında Refresh Token'ı iptal eder ve istemciyi temizler."""
        token = refresh_token if refresh_token is not None else self.refresh_token
        if not token:
            self.clear_tokens()
            return ApiResult(
                ok=True,
                status_code=200,
                data={"message": "Oturum kapatıldı.", "revoked": False},
            )
        result = self._request(
            "POST",
            "/api/auth/logout",
            json_body={"refresh_token": token},
            include_auth=False,
            _allow_refresh=False,
        )
        self.clear_tokens()
        return result

    def get_me(self) -> ApiResult:
        """15. GET /api/auth/me -> Aktif JWT token sahibinin kimlik ve rol bilgisini getirir."""
        return self._request("GET", "/api/auth/me")
