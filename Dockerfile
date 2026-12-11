# ==============================================================================
# MULTI-STAGE DOCKERFILE (Backend Flask/Gunicorn + Frontend Streamlit)
# ==============================================================================
# Tek bir Dockerfile üzerinden iki ayrı ve bağımsız optimize hedef (target) üretilir:
#   - `backend`  : 5000 portunda Gunicorn WSGI + XGBoost ML + PostgreSQL/Redis
#   - `frontend` : 8501 portunda Streamlit arayüzü (XGBoost/DB paketi içermez!)
# ==============================================================================

# ------------------------------------------------------------------------------
# AŞAMA 1: ORTAK TEMEL İMAJ (base)
# ------------------------------------------------------------------------------
# Lokal geliştirme ortamı Python 3.14 ile çalıştığı için eğitilmiş .joblib
# modellerinin pickle/scikit-learn uyumluluğunu korumak amacıyla python:3.14-slim
# taban imajını seçiyoruz. `-slim` versiyon imaj boyutunu düşük tutar.
FROM python:3.14-slim AS base

# PYTHONDONTWRITEBYTECODE=1 : Konteyner içinde gereksiz .pyc dosyaları üretmez
# PYTHONUNBUFFERED=1        : Logların anlık olarak `docker logs` ekranına düşmesini sağlar
# PIP_NO_CACHE_DIR=1        : pip indirme önbelleğini imajda saklamaz (boyutu küçültür)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Konteyner içindeki çalışma dizinini /app olarak belirle
WORKDIR /app

# Güvenlik En İyi Pratiği (Non-Root User):
# Uygulamayı konteyner içinde tam yetkili `root` yerine kısıtlı `appuser`
# kullanıcısıyla çalıştırıyoruz (olası güvenlik açıklarında etkiyi sınırlar).
RUN useradd --create-home --shell /bin/bash appuser


# ------------------------------------------------------------------------------
# AŞAMA 2: BACKEND HEDEFİ (Flask REST API + Gunicorn + XGBoost ML)
# ------------------------------------------------------------------------------
FROM base AS backend

# Kritik Linux Bağımlılığı:
# XGBoost kütüphanesi çok çekirdekli çalışma (OpenMP) için `libgomp1` sistem
# kütüphanesine ihtiyaç duyar. Yalnızca backend aşamasında kurulur; frontend
# imajına gereksiz sistem paketi eklenmez.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Docker Katman Önbelleği (Layer Caching) Optimizasyonu:
# Önce sadece requirements-backend.txt kopyalanıp bağımlılıklar kurulur.
# Kod değiştiğinde tüm ML kütüphaneleri sıfırdan kurulmaz, önbellekten gelir.
COPY requirements-backend.txt .
RUN pip install --upgrade pip && pip install -r requirements-backend.txt

# Backend kaynak kodlarını, kurulum betiklerini ve eğitilmiş ML modellerini
# `appuser` sahipliğiyle konteyner içine kopyala
COPY --chown=appuser:appuser app.py ./
COPY --chown=appuser:appuser src ./src
RUN rm -rf /app/src/frontend
COPY --chown=appuser:appuser scripts ./scripts
COPY --chown=appuser:appuser models ./models

# Yetkisiz `appuser` kullanıcısına geç
USER appuser

# Flask REST API'nin dinleyeceği portu belgele
EXPOSE 5000

# Konteyner Sağlıklılık Kontrolü (HEALTHCHECK):
# Docker her 15 saniyede bir /api/health adresini kontrol eder. Başarısız olursa
# konteyneri `unhealthy` işaretler ve frontend'in erken açılmasını engeller.
# İlk soğuk açılışta (CSV indirme + 10 bin kayıt + toplu skorlama) erken hata
# vermemesi için start-period=60s tanımlanmıştır.
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=3)" || exit 1

# Konteyner başlarken önce idempotent bootstrap_db.py ile veritabanını hazırla,
# ardından Flask'ın geliştirme sunucusu yerine production WSGI sunucusu Gunicorn'u başlat.
# `exec` kullanımı sinyallerin (CTRL+C / docker stop) doğrudan Gunicorn'a iletilmesini sağlar.
CMD ["sh", "-c", "python scripts/bootstrap_db.py && exec gunicorn --workers 2 --threads 4 --bind 0.0.0.0:5000 --timeout 120 'app:create_app()'"]


# ------------------------------------------------------------------------------
# AŞAMA 3: FRONTEND HEDEFİ (Hafif Streamlit Arayüzü — ML/DB Paketi Yok)
# ------------------------------------------------------------------------------
FROM base AS frontend

# Yalnızca Streamlit, Requests ve Plotly bağımlılıklarını kur (XGBoost/DB yok!)
COPY requirements-frontend.txt .
RUN pip install --upgrade pip && pip install -r requirements-frontend.txt

# Frontend konteyneri yalnızca HTTP API istemcisi olarak çalışır; backend
# kodları veya `.joblib` model dosyaları bu imaja hiç kopyalanmaz.
COPY --chown=appuser:appuser src/__init__.py ./src/__init__.py
COPY --chown=appuser:appuser src/frontend ./src/frontend

# Yetkisiz `appuser` kullanıcısına geç
USER appuser

# Streamlit web arayüzünün dinleyeceği portu belgele
EXPOSE 8501

# Streamlit'in yerleşik sağlık endpoint'i (/_stcore/health) üzerinden kontrol
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3)" || exit 1

# `--server.address=0.0.0.0` konteyner dışından (tarayıcıdan) erişime açar;
# `--server.headless=true` tarayıcı açmaya çalışmasını engeller.
CMD ["streamlit", "run", "src/frontend/streamlit_app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
