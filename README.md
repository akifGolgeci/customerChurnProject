# Banka Müşteri Kaybı (Churn) Tahmin & Yönetim Sistemi

[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask 3.1](https://img.shields.io/badge/Flask-3.1.3-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![Streamlit 1.67](https://img.shields.io/badge/Streamlit-1.67.0-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis 7](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://redis.io/)
[![XGBoost 3.4](https://img.shields.io/badge/XGBoost-3.4.1-EB5B28)](https://xgboost.readthedocs.io/)
[![CI](https://github.com/akifGolgeci/customerChurnProject/actions/workflows/ci.yml/badge.svg)](.github/workflows/ci.yml)

Bankacılık sektöründe müşteri kaybını (**Customer Churn**) gerçek zamanlı olarak tahmin eden, tahmin tarihçesini **3NF ilişkisel PostgreSQL** veritabanında saklayan, tekil müşteri sorgularını **Redis Cache-Aside (+ Circuit Breaker)** ile hızlandıran, **JWT + RBAC** ile korunan ve **Docker Compose** ile tek komutla ayağa kalkan uçtan uca makine öğrenmesi ve web uygulamasıdır.

---

## Temel Mimari Özellikler

* **3NF Veritabanı & ACID Bütünlüğü:** Müşteri kimliği (`customers`), finansal hesaplar (`customer_accounts`), tahmin tarihçesi (`churn_predictions`), personel hesapları (`users`) ve yenileme belirteçleri (`refresh_tokens`) 3. Normal Formda ayrılmıştır. Müşteri ekleme/güncelleme işlemleri ve ilk ML tahmini tek ACID transaction içinde yazılır.
* **Sıfır Train-Serving Skew:** Eğitim (`scripts/train_model.py`) ve canlı tahmin (`src/services/churn_service.py`) aşamaları aynı özellik mühendisliği hattını (`src/ml/features.py`) kullanır.
* **Redis Cache-Aside + Circuit Breaker:** Tekil müşteri sorguları `customer:id:<id>` ve `customer:tc:<tc>` anahtarlarıyla Redis'te tutulur (TTL: `300 sn`). Redis kapalıysa `1.5 sn` hard-timeout ve `15 sn` cooldown devresiyle uygulama çökmeden PostgreSQL fallback'ine geçer. Güncelleme/silme işlemlerinde cache anında temizlenir.
* **Kurumsal Güvenlik (JWT Access + Refresh Token Rotation + RBAC + Rate Limit):**
  * `HS256` imzalı kısa ömürlü (`15 dk`) JWT Access Token ve rol bazlı yetkilendirme (`admin` / `analyst`).
  * **Refresh Token Rotation & Reuse Detection (`24 saat` / `1440 dk`):** Her girişte kriptografik opaque Refresh Token üretilir ve PostgreSQL `refresh_tokens` tablosunda yalnızca tek yönlü **SHA-256** özeti saklanır. Access Token `401` döndüğünde istemci `/api/auth/refresh` üzerinden eski token'ı atomik olarak iptal edip yeni çift (`15 dk` Access + `24 saat` Refresh) alır; iptal edilmiş bir token tekrar kullanılırsa kullanıcının tüm oturumları kapatılır. `/api/auth/logout` token'ı sunucuda kalıcı olarak iptal eder.
  * **Brute-Force Koruması:** Genel API limiti `200/dk`, `/api/auth/login` limiti `10/dk`, `/api/auth/refresh` ve `/logout` limiti `30/dk` (`Redis` destekli, kapalıysa `memory://` fallback).
* **Global Hata Yönetimi & OpenAPI 3.1:** Pydantic v2 ile toplanan tüm alan doğrulama hataları ve özel uygulama istisnaları `ErrorResponseDTO` şemasında tek merkezden JSON olarak döner; `/apidocs` üzerinden canlı Swagger UI yayınlanır.
* **Optimize Multi-Stage Docker:** `Dockerfile` içinde `backend` (XGBoost + Gunicorn + `libgomp1`) ve `frontend` (yalnızca Streamlit/Plotly, ML/DB paketi yok) ayrılmıştır; iki servis de kısıtlı `appuser` ve `HEALTHCHECK` ile çalışır.

---

## Uçtan Uca Mimari ve İş Akışı Diyagramı

![Uçtan Uca Sistem Mimarisi ve İş Akışı](docs/architecture_workflow.svg)

### Bileşen Etkileşim Akışı

```mermaid
flowchart LR
    U["Kullanıcı (Admin / Analyst)"] -->|"HTTP :8501"| FE["Streamlit Arayüzü (churn_frontend)"]
    S["Swagger UI / Postman"] -->|"HTTP :5000/apidocs"| SEC

    subgraph DOCKER["Docker Compose Ağı (churn_network)"]
        FE -->|"JSON + Bearer JWT"| SEC["Güvenlik Kapısı (CORS, Rate Limit, JWT, RBAC)"]
        subgraph BE["Flask + Gunicorn Backend (churn_backend :5000)"]
            SEC --> CTRL["Controllers & Pydantic v2 DTOs"]
            CTRL --> SRV["Services (Auth, Customer, Churn)"]
            SRV --> ML["XGBoost Pipeline + features.py"]
            SRV --> REPO["Repositories (SQLAlchemy Core Pool)"]
        end
        SRV <-->|"Cache HIT/MISS & Invalidation"| REDIS["Redis 7 (churn_redis :6379)"]
        REPO <-->|"ACID SQL Transactions"| PG["PostgreSQL 16 (churn_postgres :5432)"]
    end
```

### İstek & Refresh Token Rotation Yaşam Döngüsü

```mermaid
sequenceDiagram
    autonumber
    actor User as Admin / Analyst
    participant FE as Streamlit (session_state)
    participant API as Flask API + Decorators
    participant Redis as Redis Cache (7)
    participant DB as PostgreSQL (3NF + Auth)
    participant ML as XGBoost Pipeline

    User->>FE: Giriş yap (POST /api/auth/login)
    FE->>API: Kullanıcı adı & şifre
    API->>DB: users PBKDF2 doğrulama + refresh_tokens SHA-256 INSERT
    DB-->>API: Doğrulandı (role = admin/analyst)
    API-->>FE: Access Token (15 dk) + Refresh Token (24 saat)

    User->>FE: Müşteri Ara (ID: 1)
    FE->>API: GET /api/customers/lookup?customer_id=1 (Bearer JWT)
    API->>Redis: GET customer:id:1
    alt Cache MISS veya Redis Kapalı
        Redis-->>API: None (Fallback)
        API->>DB: LATERAL JOIN ile profil + son tahmin
        DB-->>API: Müşteri satırı
        API->>Redis: SET customer:id:1 & customer:tc:... (TTL 300s)
    else Cache HIT
        Redis-->>API: Önbellekteki JSON (~1 ms)
    end
    API-->>FE: 200 OK (data_source + profil)

    Note over FE,DB: 15 dk sonra Access Token dolarsa (HTTP 401):
    FE->>API: POST /api/auth/refresh (Refresh Token)
    API->>DB: ACID Token Rotation (eski token revoked=TRUE + yeni token INSERT)
    API-->>FE: Yeni Access (15 dk) + Yeni Refresh (24 saat)
    FE->>API: Orijinal isteği yeni Access Token ile tekrarla

    User->>FE: Çıkış Yap (POST /api/auth/logout)
    FE->>API: Refresh Token iptal isteği
    API->>DB: UPDATE refresh_tokens SET revoked = TRUE
```

---

## Veritabanı Tasarımı (3NF + Kimlik Doğrulama)

Şema `scripts/init_database.py` ile idempotent (`IF NOT EXISTS`) olarak kurulur; ayrıca `customers`, `customer_accounts`, `churn_predictions` ve `refresh_tokens` üzerinde B-Tree performans indeksleri (`idx_predictions_latest`, `idx_predictions_churn_prob`, `idx_refresh_tokens_user_active` vb.) bulunur.

```mermaid
erDiagram
    customers ||--|| customer_accounts : "1:1 (ON DELETE CASCADE)"
    customers ||--o{ churn_predictions : "1:N Tahmin Tarihçesi (ON DELETE CASCADE)"
    users ||--o{ refresh_tokens : "1:N Refresh Token (ON DELETE CASCADE)"

    customers {
        INT customer_id PK
        VARCHAR tc_no UK "11 haneli benzersiz"
        VARCHAR first_name
        VARCHAR last_name
        VARCHAR gender "Male / Female"
        DATE date_of_birth "Dinamik yaş için"
        VARCHAR city "İstanbul / Ankara / İzmir"
    }

    customer_accounts {
        INT account_id PK
        INT customer_id FK "UNIQUE"
        INT credit_score "300 - 850"
        NUMERIC balance "NUMERIC(12,2), max 100M TL"
        INT tenure "0 - 50 yıl"
        INT num_of_products "1 - 10"
        BOOLEAN has_credit_card
        BOOLEAN is_active_member
        NUMERIC estimated_salary "NUMERIC(12,2), max 50M TL"
        BOOLEAN is_churned
    }

    churn_predictions {
        INT prediction_id PK
        INT customer_id FK
        BOOLEAN predicted_churn
        NUMERIC churn_probability "NUMERIC(5,4)"
        VARCHAR model_version
        TIMESTAMP prediction_date "Audit Log"
    }

    users {
        INT user_id PK
        VARCHAR username UK
        TEXT password_hash "PBKDF2-SHA256"
        VARCHAR role "CHECK (admin, analyst)"
        TIMESTAMP created_at
    }

    refresh_tokens {
        INT token_id PK
        INT user_id FK
        VARCHAR token_hash UK "SHA-256 (64 char)"
        TIMESTAMPTZ expires_at "24 saat"
        BOOLEAN revoked
        TIMESTAMPTZ created_at
    }
```

---

## Makine Öğrenmesi Hattı (XGBoost Pipeline)

Model `scripts/train_model.py` ile PostgreSQL üzerinden çekilen **10.000+** müşteri kaydı (`%80 eğitim / %20 test`, `stratify=y`) üzerinde eğitilmiştir.

* **Model Versiyonu:** `XGBoost_Advanced_F1_Maximized_v4.0`
* **Ön İşleme Zinciri (`ColumnTransformer` + `Pipeline`):**
  * Sayısal sütunlar → `StandardScaler`
  * Kategorik sütunlar (`city`, `gender`) → `OneHotEncoder(drop='first', handle_unknown='ignore')`
  * İkili bayraklar (`is_active_member`, `is_low_credit`, `is_zero_balance`) → `passthrough`
* **Türetilen Özellikler (`src/ml/features.py` — Toplam 13 Girdi Sütunu):**
  1. `balance_salary_ratio`: `balance / (estimated_salary + 1e-6)` (sıfır maaş bölme korumalı)
  2. `age_product_risk`: `age * num_of_products`
  3. `is_low_credit`: `credit_score < 400` ikili bayrağı
  4. `is_zero_balance`: `balance == 0` ikili bayrağı
* **Hiperparametre Optimizasyonu & Seçilen Parametreler:** `RandomizedSearchCV` (`n_iter=15`, `cv=3`, `scoring='f1'`) sonucu kayıtlı `models/churn_xgboost_pipeline.joblib` parametreleri:
  * `n_estimators=100`, `max_depth=7`, `learning_rate=0.1`, `subsample=1.0`, `colsample_bytree=1.0`, `gamma=5`, `min_child_weight=5`, `scale_pos_weight≈3.91` (sınıf dengesizliği telafisi)
* **Dinamik Karar Eşiği (`models/optimal_threshold.joblib`):** `precision_recall_curve` üzerinden F1 skorunu maksimize eden optimum eşik **`0.6498`** (`%64,98`).
* **Risk Segmentasyonu (`ChurnService.classify_risk_level`):**
  * **Düşük Risk:** `olasılık < 0.35`
  * **Orta Risk (Erken Uyarı):** `0.35 <= olasılık < 0.6498`
  * **Yüksek Risk (Kritik Alarm):** `olasılık >= 0.6498` (`predicted_churn = True`)

### Test Kümesi Değerlendirme Metrikleri (`2.001` örnek | Eşik: `0.6498`)

| Metrik | Test Sonucu | Karmaşıklık Matrisi | Değer |
| :--- | :---: | :--- | :---: |
| **Accuracy** | **%85,41** | Doğru Kalanlar (`TN`) | `1456` |
| **Precision** | **%64,87** | Yanlış Alarm (`FP`) | `137` |
| **Recall** | **%62,01** | Kaçırılanlar (`FN`) | `155` |
| **F1-Score** | **%63,41** | Yakalananlar (`TP`) | `253` |
| **ROC-AUC** | **%86,08** | Toplam Test Kaydı | `2001` |

### Eğitilmiş Modelin Özellik Önem Sıralaması (`feature_importances_`)

| Sıra | Dönüştürülmüş Özellik | Modeldeki Ağırlığı (%) |
| :---: | :--- | :---: |
| 1 | `num_of_products` | **%24,31** |
| 2 | `age` | **%17,48** |
| 3 | `is_active_member` | **%10,95** |
| 4 | `is_zero_balance` *(türetilen)* | **%10,04** |
| 5 | `age_product_risk` *(türetilen)* | **%6,55** |
| 6 | `city_İstanbul` | %4,93 |
| 7 | `balance` | %4,52 |
| 8 | `city_İzmir` | %4,38 |
| 9 | `balance_salary_ratio` *(türetilen)* | %4,29 |
| 10 | `gender_Male` | %3,82 |
| 11 | `tenure` | %2,95 |
| 12 | `credit_score` | %2,92 |
| 13 | `estimated_salary` | %2,85 |
| 14 | `is_low_credit` *(türetilen)* | %0,00 |

> Yeniden eğitim almak isterseniz PostgreSQL ayaktayken `python scripts/train_model.py` komutunu çalıştırabilirsiniz.

---

## Kurulum ve Çalıştırma

### A) Docker Compose ile Tek Komutla Kurulum (Önerilen)

1. Ortam değişkenleri şablonunu kopyalayın ve güçlü şifrelerinizi tanımlayın:
   ```bash
   cp .env.example .env
   ```
   *(Windows PowerShell için: `Copy-Item .env.example .env`)*
   `.env` dosyasında en azından `DB_PASSWORD`, `JWT_SECRET_KEY` (≥ 32 karakter), `DEFAULT_ADMIN_PASSWORD` ve `DEFAULT_ANALYST_PASSWORD` alanlarını doldurun; uygulama fail-fast güvenlik politikası gereği boş şifreyle başlamaz.

2. Tüm altyapıyı (`postgres`, `redis`, `backend`, `frontend`) derleyip başlatın:
   ```bash
   docker compose up --build
   ```
   `backend` başlarken `scripts/bootstrap_db.py` otomatik çalışır: tabloları oluşturur, 10.000 müşteriyi ve başlangıç tahminlerini idempotent olarak yükler, `admin`/`analyst` hesaplarını `.env` şifreleriyle hash'leyip kaydeder.

3. Servis adresleri:
   * **Streamlit Web Arayüzü:** http://localhost:8501
   * **Swagger UI (OpenAPI 3.1):** http://localhost:5000/apidocs
   * **Sistem Sağlık Kontrolü:** http://localhost:5000/api/health
   * **PostgreSQL (Host Portu):** `localhost:5434` *(iç ağda `postgres:5432`)*
   * **Redis (Host Portu):** `localhost:6380` *(iç ağda `redis:6379`)*

### B) Yerel Geliştirme Ortamı (`.venv`)

```bash
# 1. Sanal ortam oluştur ve bağımlılıkları yükle
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. PostgreSQL ve Redis ayağa kaldırıldıktan sonra şemayı + örnek veriyi kur
python scripts/init_database.py

# 3. Backend REST API sunucusunu başlat (1. Terminal)
python app.py

# 4. Streamlit arayüzünü başlat (2. Terminal)
streamlit run src/frontend/streamlit_app.py
```

---

## Ortam Değişkenleri (`.env`) Referansı

| Değişken | Zorunlu? | Varsayılan / Örnek | Açıklama |
| :--- | :---: | :--- | :--- |
| `DB_HOST` | Hayır | `localhost` *(Docker: `postgres`)* | PostgreSQL sunucu adresi |
| `DB_PORT` | Hayır | `5432` | PostgreSQL iç bağlantı portu |
| `DB_EXTERNAL_PORT` | Hayır | `5434` | Docker PostgreSQL'in host makineye açıldığı port (`localhost:5434`) |
| `DB_USER` | Hayır | `postgres` | Veritabanı kullanıcı adı |
| `DB_PASSWORD` | **Evet (Fail-Fast)** | — | Veritabanı şifresi (kodda sabitlenmez) |
| `DB_NAME` | Hayır | `churn_db` | Veritabanı adı |
| `REDIS_HOST` | Hayır | `localhost` *(Docker: `redis`)* | Redis sunucu adresi |
| `REDIS_PORT` | Hayır | `6379` | Redis iç bağlantı portu |
| `REDIS_EXTERNAL_PORT` | Hayır | `6380` | Docker Redis'in host makineye açıldığı port (`localhost:6380`) |
| `CACHE_TTL_SECONDS` | Hayır | `300` | Müşteri önbellek yaşam süresi (sn) |
| `API_HOST` / `API_PORT` | Hayır | `0.0.0.0` / `5000` | Flask API dinleme adresi ve portu |
| `API_BASE_URL` | Hayır | `http://localhost:5000` | Streamlit istemcisinin bağlandığı API URL'i |
| `JWT_SECRET_KEY` | **Evet (Fail-Fast)** | *(≥ 32 karakter)* | HS256 JWT imzalama gizli anahtarı |
| `JWT_EXPIRATION_MINUTES` | Hayır | `15` | JWT Access Token geçerlilik süresi (dk) |
| `REFRESH_TOKEN_EXPIRATION_MINUTES` | Hayır | `1440` | PostgreSQL Refresh Token geçerlilik süresi (dk — 24 saat) |
| `CORS_ORIGINS` | Hayır | `http://localhost:8501,http://127.0.0.1:8501` | İzin verilen Frontend kökenleri |
| `DEFAULT_ADMIN_PASSWORD` | **Evet (Fail-Fast)** | — | İlk kurulumdaki `admin` hesabı şifresi |
| `DEFAULT_ANALYST_PASSWORD` | **Evet (Fail-Fast)** | — | İlk kurulumdaki `analyst` hesabı şifresi |

---

## Yetkilendirme (RBAC) ve REST API Uç Noktaları

### Rol Matrisi

| Yetki / İşlem | `admin` | `analyst` |
| :--- | :---: | :---: |
| Sistem Sağlığı (`GET /api/health`) | ✅ | ✅ |
| Müşteri Listesi, Filtreleme, Arama, Tarihçe, CSV | ✅ | ✅ |
| Canlı What-If Churn Simülasyonu (`POST /api/predict`) | ✅ | ✅ |
| Müşteri Ekleme / Güncelleme / Silme (CRUD) | ✅ | ❌ (`403`) |
| Tekil & Toplu Yeniden Skorlama | ✅ | ❌ (`403`) |

### API Uç Noktaları (15 Endpoint)

| Metot | Yol | Yetki | Açıklama |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Herkese Açık | PostgreSQL, XGBoost ve Redis (`UP`/`DEGRADED`/`DOWN`) kontrolü |
| `POST` | `/api/auth/login` | Herkese Açık (`10/dk`) | Kullanıcı adı/şifre ile `15 dk` Access + `24 saat` Refresh Token üretir |
| `POST` | `/api/auth/refresh` | Herkese Açık (`30/dk`) | Refresh Token Rotation ile yeni Access + Refresh Token çifti döner |
| `POST` | `/api/auth/logout` | Herkese Açık (`30/dk`) | Veritabanındaki Refresh Token'ı (`revoked = TRUE`) iptal eder |
| `GET` | `/api/auth/me` | `admin`, `analyst` | Aktif token sahibinin kimlik ve rol bilgisini döner |
| `GET` | `/api/customers` | `admin`, `analyst` | Sayfalamalı tüm müşteriler (`risk_level` + `min_risk`/`max_risk` filtreli) |
| `GET` | `/api/customers/risky` | `admin`, `analyst` | Model eşiği üzerindeki riskli müşteriler (sayfalamalı) |
| `GET` | `/api/customers/lookup` | `admin`, `analyst` | `tc_no` veya `customer_id` ile Redis Cache destekli tekil sorgu |
| `GET` | `/api/customers/<id>/history` | `admin`, `analyst` | Müşterinin sayfalanmış geçmiş churn tahmin kayıtları |
| `POST` | `/api/predict` | `admin`, `analyst` | DB'ye yazmadan canlı What-If simülasyonu ve risk faktörleri |
| `POST` | `/api/customers` | `admin` | Yeni müşteri + ilk ML tahmini (3 tabloya ACID INSERT) |
| `PUT` | `/api/customers/<id>` | `admin` | Güncelleme + yeniden skorlama + tarihçeye ekleme + Cache temizliği |
| `DELETE` | `/api/customers/<id>` | `admin` | `ON DELETE CASCADE` silme + Redis Cache temizliği |
| `POST` | `/api/customers/<id>/predict` | `admin` | Tekil müşteriyi güncel verisiyle yeniden skorlar |
| `POST` | `/api/customers/predict-all` | `admin` | Tüm müşterileri vektörel toplu skorlar ve `SCAN` ile cache temizler |

---

## Testler, Statik Analiz ve CI/CD

Testler her mimari katmanı izole edecek şekilde 7 modülde toplanmıştır (**82 birim testi**):

| Modül | Kapsadığı Katman |
| :--- | :--- |
| `tests/test_dtos.py` | Pydantic v2 DTO doğrulamaları, Türkçe tarih, finansal kesme, bakiye/maaş üst sınırları |
| `tests/test_ml_features.py` | `features.py` (13 sütun sırası, 0 maaş koruması), `ChurnService` eşik ve `predict_batch` |
| `tests/test_cache.py` | `RedisCacheClient` HIT/MISS, fallback, 15 sn cooldown circuit breaker, `SCAN` invalidation |
| `tests/test_security.py` | Access (15 dk) & Refresh Token (24 saat) imza/SHA-256, `/refresh` & `/logout`, Reuse Detection, RBAC, Rate Limiter (`429`), fail-fast config |
| `tests/test_services.py` | `CustomerService` & `AuthService` iş kuralları, atomik Token Rotation, `404`/`409` akışları, anti-enumeration |
| `tests/test_repositories.py` | Mock SQLAlchemy `Engine` ile parametreli SQL, `RefreshTokenRepository`, allowlist güncelleme ve ACID transaction |
| `tests/test_controllers.py` | Flask endpoint validasyonları, `ErrorResponseDTO`, `/api/health`, OpenAPI 3.1, `ChurnApiClient` 401 auto-refresh, tarih seçici |

```bash
# Tüm birim testlerini çalıştır
python -m unittest discover -s tests -v

# Statik analiz (Ruff)
ruff check .
```

Her `push` ve `pull_request` işleminde GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) otomatik olarak **Ruff Lint → 82 Birim Testi → `docker compose config -q`** adımlarını doğrular.

---

## Proje Klasör Yapısı

```text
proje_ml_db/
├── .github/workflows/ci.yml     # GitHub Actions CI akışı (Ruff + Unittest + Compose)
├── docs/
│   └── architecture_workflow.svg # Uçtan uca sistem mimarisi ve iş akışı diyagramı
├── models/
│   ├── churn_xgboost_pipeline.joblib
│   └── optimal_threshold.joblib
├── scripts/
│   ├── init_database.py         # 3NF + users/refresh_tokens şema kurulumu, zenginleştirme ve seed
│   ├── train_model.py           # XGBoost + RandomizedSearchCV eğitimi ve metrik raporu
│   └── bootstrap_db.py          # Docker açılışında idempotent DB/ML hazırlık betiği
├── src/
│   ├── cache/redis_client.py    # Redis Cache-Aside + 15 sn Cooldown Circuit Breaker
│   ├── config/                  # db, redis, api, security, logger, swagger_spec
│   ├── controllers/             # Auth ve Customer REST Controller Blueprint'leri
│   ├── dtos/                    # Pydantic v2 Request/Response/Error şemaları
│   ├── exceptions/              # Özel HTTP istisnaları ve Global Exception Handler
│   ├── frontend/                # Streamlit çok ekranlı UI, date_picker, api_client, auth_state
│   ├── ml/features.py           # Ortak özellik mühendisliği (Single Source of Truth)
│   ├── repositories/            # Parametreli SQL ve ACID Transaction katmanı
│   ├── security/                # JWT, RBAC dekoratörleri, Rate Limiter, güvenlik başlıkları
│   ├── services/                # AuthService, CustomerService, ChurnService
│   └── validations/             # Ortak alan doğrulayıcıları ve finansal üst sınırlar
├── tests/                       # 7 katmanlı birim testi paketi (82 test)
├── app.py                       # Flask Uygulama Fabrikası (create_app)
├── Dockerfile                   # Multi-stage (base -> backend / frontend) optimize imaj
├── docker-compose.yml           # postgres + redis + backend + frontend orkestrasyonu
├── pyproject.toml               # Ruff statik analiz ayarları
├── requirements.txt             # Lokal kurulum (-r backend & frontend)
├── requirements-backend.txt     # Sabitlenmiş (==) Backend & ML bağımlılıkları
├── requirements-frontend.txt    # Sabitlenmiş (==) hafif Frontend bağımlılıkları
└── .env.example                 # Ortam değişkenleri şablonu
```
