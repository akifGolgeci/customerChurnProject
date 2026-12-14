"""
==============================================================================
OPENAPI 3.1 / SWAGGER ŞEMA ÜRETİCİSİ (src/config/swagger_spec.py)
==============================================================================
swagger_spec.py Nedir, Neden Var ve İçinde Ne Var?

1. Neden Var?
   Python 3.14 ile uyumsuz olan eski flasgger kütüphanesi yerine, doğrudan
   Pydantic DTO sınıflarımızdan (.model_json_schema) beslenen modern bir
   OpenAPI 3.1.0 dokümantasyonu üretmek için yazılmıştır.

2. Ne İşimize Yarar?
   - app.py bu şemayı /api/openapi.json adresinde yayınlar ve /apidocs
     üzerindeki interaktif Swagger UI arayüzünü besler.
   - Postman'e gerek kalmadan tarayıcıdan tüm endpoint'leri görüp, örnek
     JSON'larla canlı istek atabilmemizi sağlar.
   - Tek kaynak prensibiyle çalışır: DTO'ya yeni bir alan eklendiğinde
     dokümantasyon şeması da otomatik güncellenir.

3. İçeriği:
   - _extract_pydantic_schemas(models): dto_models listesindeki her Pydantic
     DTO üzerinde .model_json_schema() çağırır, iç içe alt modelleri ($defs)
     ayırır ve OpenAPI components.schemas bölümüne yerleştirir.
   - build_openapi_spec(): OpenAPI 3.1.0 üst bilgisini (info), şemaları
     (components.schemas) ve tüm API uç noktalarının (paths) parametrelerini,
     örnek gövdelerini (example) ve beklenen HTTP durum kodlarını döndürür.
==============================================================================
"""

from typing import Dict, Type
from pydantic import BaseModel
from src.dtos.auth_dto import (
    LoginRequestDTO,
    LoginResponseDTO,
    LogoutResponseDTO,
    RefreshTokenRequestDTO,
    UserInfoDTO,
)
from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerCreateResponseDTO,
    CustomerDeleteResponseDTO,
    CustomerResponseDTO,
    CustomerUpdateRequestDTO,
    CustomerUpdateResponseDTO,
    PaginatedCustomersResponseDTO,
)
from src.dtos.error_dto import ErrorResponseDTO
from src.dtos.prediction_dto import (
    BatchPredictionResponseDTO,
    PaginatedRiskyCustomersResponseDTO,
    PredictSimulationRequestDTO,
    PredictSimulationResponseDTO,
    PredictionHistoryResponseDTO,
)


def _extract_pydantic_schemas(models: list[Type[BaseModel]]) -> Dict:
    """Pydantic DTO'larının JSON şemalarını OpenAPI components.schemas formatına çevirir."""
    schemas = {}
    for model in models:
        raw_schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
        defs = raw_schema.pop("$defs", {})
        for def_name, def_schema in defs.items():
            schemas[def_name] = def_schema
        schemas[model.__name__] = raw_schema
    return schemas


def build_openapi_spec() -> Dict:
    """Tüm API uç noktalarını, parametrelerini ve DTO şemalarını içeren OpenAPI 3.1 sözlüğü döndürür."""
    dto_models = [
        LoginRequestDTO,
        RefreshTokenRequestDTO,
        LoginResponseDTO,
        LogoutResponseDTO,
        UserInfoDTO,
        CustomerCreateRequestDTO,
        CustomerCreateResponseDTO,
        CustomerUpdateRequestDTO,
        CustomerUpdateResponseDTO,
        CustomerDeleteResponseDTO,
        CustomerResponseDTO,
        PaginatedCustomersResponseDTO,
        PredictSimulationRequestDTO,
        PredictSimulationResponseDTO,
        PredictionHistoryResponseDTO,
        PaginatedRiskyCustomersResponseDTO,
        BatchPredictionResponseDTO,
        ErrorResponseDTO,
    ]

    return {
        # OpenAPI 3.1.0, Pydantic v2'nin ürettiği JSON Schema 2020-12 (anyOf/null) yapısını tam destekler
        "openapi": "3.1.0",
        "info": {
            "title": "Banka Müşteri Kaybı (Churn) Tahmin & Yönetim API",
            "version": "1.0.0",
            "description": (
                "PostgreSQL (3NF), Redis Cache (Fallback), XGBoost ML Pipeline ve "
                "Katmanlı Flask Mimarisi ile geliştirilmiş kurumsal bankacılık API dokümantasyonu.\n\n"
                "**Güvenlik & Oturum Politikası:**\n"
                "- JWT Bearer Kimlik Doğrulama + Rol Bazlı Yetkilendirme (`admin` ve `analyst`)\n"
                "- Access Token (15 dk) + Refresh Token (24 saat / 1440 dk): PostgreSQL `refresh_tokens` "
                "tablosunda SHA-256 özetiyle saklanır; `/api/auth/refresh` üzerinde Token Rotation "
                "ve Reuse Detection uygulanır (`/api/auth/logout` ile sunucu taraflı iptal)\n"
                "- Brute-force koruması: IP başına genel 200/dk, `/api/auth/login` 10/dk limit"
            ),
        },
        "servers": [{"url": "/", "description": "Aktif Sunucu"}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                    "description": (
                        "POST /api/auth/login ile alınan 15 dk süreli JWT Access Token'ı girin "
                        "(yalnızca token metni). Süre dolduğunda POST /api/auth/refresh ile 24 saat "
                        "süreli Refresh Token üzerinden yenileyebilirsiniz."
                    ),
                }
            },
            "schemas": _extract_pydantic_schemas(dto_models),
        },
        "paths": {
            "/api/health": {
                "get": {
                    "tags": ["Sistem"],
                    "summary": "Sistem Sağlık Kontrolü (DB, ML Model, Redis)",
                    "responses": {
                        "200": {"description": "PostgreSQL ve XGBoost hazır (UP veya DEGRADED)"},
                        "503": {"description": "Kritik bileşenlerden biri çalışmıyor"},
                    },
                }
            },
            "/api/auth/login": {
                "post": {
                    "tags": ["Kimlik Doğrulama (JWT)"],
                    "summary": "Kullanıcı Girişi (JWT Bearer Token Al — Dakikada maks. 10 deneme)",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/LoginRequestDTO"},
                                "example": {"username": "admin", "password": "<admin_sifreniz>"},
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Giriş başarılı, JWT Bearer token döndü",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/LoginResponseDTO"}}},
                        },
                        "401": {"description": "Kullanıcı adı veya şifre hatalı"},
                        "429": {"description": "Çok fazla giriş denemesi (Rate Limit)"},
                    },
                }
            },
            "/api/auth/refresh": {
                "post": {
                    "tags": ["Kimlik Doğrulama (JWT)"],
                    "summary": "Refresh Token ile Access & Refresh Token Yenile (Token Rotation — 30/dk)",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/RefreshTokenRequestDTO"},
                                "example": {"refresh_token": "<login_yanitindaki_refresh_token>"},
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Token çifti başarıyla yenilendi (eski refresh token iptal edildi)",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/LoginResponseDTO"}}},
                        },
                        "401": {"description": "Refresh token geçersiz, süresi dolmuş veya daha önce kullanılmış"},
                        "429": {"description": "Çok fazla yenileme denemesi (Rate Limit)"},
                    },
                }
            },
            "/api/auth/logout": {
                "post": {
                    "tags": ["Kimlik Doğrulama (JWT)"],
                    "summary": "Çıkış Yap (Refresh Token'ı Veritabanında İptal Et)",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/RefreshTokenRequestDTO"},
                                "example": {"refresh_token": "<iptal_edilecek_refresh_token>"},
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Oturum sunucu tarafında sonlandırıldı",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/LogoutResponseDTO"}}},
                        },
                    },
                }
            },
            "/api/auth/me": {
                "get": {
                    "tags": ["Kimlik Doğrulama (JWT)"],
                    "summary": "Aktif Oturum Sahibi Kullanıcı Bilgisi",
                    "security": [{"BearerAuth": []}],
                    "responses": {
                        "200": {
                            "description": "Token içindeki kullanıcı kimliği ve rolü",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/UserInfoDTO"}}},
                        },
                        "401": {"description": "Token eksik, geçersiz veya süresi dolmuş"},
                    },
                }
            },
            "/api/customers/lookup": {
                "get": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "T.C. Kimlik No veya Müşteri ID ile Tekil Müşteri Sorgula (Redis Cache Destekli)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "tc_no", "in": "query", "schema": {"type": "string"}, "description": "11 Haneli T.C. Kimlik No"},
                        {"name": "customer_id", "in": "query", "schema": {"type": "integer"}, "description": "Müşteri ID (örn: 1)"},
                    ],
                    "responses": {
                        "200": {
                            "description": "Müşteri profili ve en son tarihli churn tahmini",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/CustomerResponseDTO"}}},
                        },
                        "404": {"description": "Müşteri bulunamadı"},
                    },
                }
            },
            "/api/customers/{customer_id}/history": {
                "get": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Müşterinin Geçmiş Churn Tahmin Tarihçesi (Sayfalamalı)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "customer_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                        {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 10}},
                    ],
                    "responses": {
                        "200": {
                            "description": "Zaman sıralı geçmiş tahmin listesi",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PredictionHistoryResponseDTO"}}},
                        },
                        "404": {"description": "Müşteri bulunamadı"},
                    },
                }
            },
            "/api/customers/risky": {
                "get": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Riskli Müşterileri Sayfalamalı (Paging) Listele (Varsayılan: 50 kayıt)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                    ],
                    "responses": {
                        "200": {
                            "description": "Sayfalanmış riskli müşteriler listesi",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PaginatedRiskyCustomersResponseDTO"}}},
                        }
                    },
                }
            },
            "/api/customers": {
                "get": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Tüm Müşterileri Sayfalamalı ve Opsiyonel Risk Aralığıyla Listele (Varsayılan: 50 kayıt)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "risk_level", "in": "query", "required": False, "schema": {"type": "string", "enum": ["low", "medium", "high"]}, "description": "Opsiyonel risk seviyesi ('low', 'medium', 'high')"},
                        {"name": "min_risk", "in": "query", "required": False, "schema": {"type": "number"}, "description": "Opsiyonel minimum risk olasılığı (0.0 - 1.0)"},
                        {"name": "max_risk", "in": "query", "required": False, "schema": {"type": "number"}, "description": "Opsiyonel maksimum risk olasılığı (0.0 - 1.0)"},
                    ],
                    "responses": {
                        "200": {
                            "description": "Sayfalanmış tüm müşteriler listesi",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PaginatedCustomersResponseDTO"}}},
                        },
                        "400": {"description": "Geçersiz sayfa veya risk aralığı parametresi"},
                    },
                },
                "post": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Yeni Müşteri Ekle + İlk Churn Tahminini Veritabanına Kaydet (Yalnızca admin)",
                    "security": [{"BearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CustomerCreateRequestDTO"},
                                "example": {
                                    "tc_no": "48291038472",
                                    "first_name": "Ahmet",
                                    "last_name": "Yılmaz",
                                    "gender": "Male",
                                    "date_of_birth": "15-05-1982",
                                    "city": "Ankara",
                                    "credit_score": 680,
                                    "balance": 125000.0,
                                    "tenure": 4,
                                    "num_of_products": 3,
                                    "has_credit_card": True,
                                    "is_active_member": False,
                                    "estimated_salary": 95000.0,
                                },
                            }
                        },
                    },
                    "responses": {
                        "201": {"description": "Müşteri ve ilk tahmin kaydedildi"},
                        "400": {"description": "DTO doğrulama hatası"},
                        "409": {"description": "Mükerrer T.C. Kimlik Numarası"},
                    },
                }
            },
            "/api/customers/{customer_id}": {
                "put": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Müşteriyi Güncelle + Sadece Bu Müşteri İçin Yeni Tahmin Üret (Yalnızca admin)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "customer_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CustomerUpdateRequestDTO"},
                                "example": {
                                    "balance": 0.0,
                                    "is_active_member": False,
                                    "num_of_products": 3,
                                },
                            }
                        },
                    },
                    "responses": {
                        "200": {"description": "Güncelleme başarılı, yeni tahmin tarihçeye eklendi"},
                        "400": {"description": "Validasyon veya null değer hatası"},
                        "404": {"description": "Müşteri bulunamadı"},
                    },
                },
                "delete": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Müşteriyi Sil (CASCADE + Cache Invalidation — Yalnızca admin)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "customer_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {
                        "200": {"description": "Müşteri silindi"},
                        "404": {"description": "Müşteri bulunamadı"},
                    },
                },
            },
            "/api/predict": {
                "post": {
                    "tags": ["Yapay Zeka Simülasyonu"],
                    "summary": "Canlı Churn Simülasyonu (Veritabanına Kaydetmez, Grafik Faktörleri Döner)",
                    "security": [{"BearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/PredictSimulationRequestDTO"},
                                "example": {
                                    "gender": "Female",
                                    "city": "Ankara",
                                    "age": 48,
                                    "credit_score": 610,
                                    "balance": 140000.0,
                                    "tenure": 5,
                                    "num_of_products": 3,
                                    "is_active_member": False,
                                    "estimated_salary": 85000.0,
                                },
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Anlık olasılık, risk seviyesi, tavsiye ve grafik faktörleri",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/PredictSimulationResponseDTO"}}},
                        }
                    },
                }
            },
            "/api/customers/{customer_id}/predict": {
                "post": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Tekil Müşteri İçin İsteğe Bağlı Yeniden Skorlama (Yalnızca admin)",
                    "security": [{"BearerAuth": []}],
                    "parameters": [
                        {"name": "customer_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {
                        "200": {
                            "description": "Yeni tahmin üretildi ve tarihçeye eklendi",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/CustomerUpdateResponseDTO"}}},
                        },
                        "404": {"description": "Müşteri bulunamadı"},
                    },
                }
            },
            "/api/customers/predict-all": {
                "post": {
                    "tags": ["Müşteri İşlemleri"],
                    "summary": "Tüm Müşteriler İçin Toplu Churn Yeniden Skorlama (Yalnızca admin)",
                    "security": [{"BearerAuth": []}],
                    "responses": {
                        "200": {
                            "description": "Tüm müşteriler yeniden skorlandı ve önbellek temizlendi",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/BatchPredictionResponseDTO"}}},
                        }
                    },
                }
            },
        },
    }
