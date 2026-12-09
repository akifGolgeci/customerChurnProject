"""
==============================================================================
MÜŞTERİ ORKESTRASYON SERVİSİ (services/customer_service.py)
==============================================================================
Spring Boot'taki @Service katmanının Python karşılığıdır.
Controller ile Repository arasında köprü kurar:
- Redis Cache kontrolü ve Cache Invalidation işlemlerini yönetir.
- Müşteri ekleme (POST) ve güncelleme (PUT) sırasında ChurnService'i çağırarak
  ilgili müşteri için yapay zeka tahminini tetikler.
- Ham veritabanı kayıtlarını temiz Response DTO nesnelerine dönüştürür.
==============================================================================
"""

from datetime import date
import math
import time
from typing import Dict, Optional
import pandas as pd
from src.cache.redis_client import RedisCacheClient
from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerCreateResponseDTO,
    CustomerDeleteResponseDTO,
    CustomerListItemDTO,
    CustomerResponseDTO,
    CustomerUpdateRequestDTO,
    CustomerUpdateResponseDTO,
    PaginatedCustomersResponseDTO,
)
from src.dtos.prediction_dto import (
    BatchPredictionResponseDTO,
    PaginatedRiskyCustomersResponseDTO,
    PredictionHistoryItemDTO,
    PredictionHistoryResponseDTO,
    PredictionSummaryDTO,
    RiskyCustomerItemDTO,
)
from src.exceptions.exceptions import BusinessValidationError, CustomerNotFoundError
from src.config.logger import get_logger
from src.ml.features import MODEL_VERSION
from src.repositories.customer_repository import CustomerRepository
from src.services.churn_service import ChurnService

logger = get_logger(__name__)


class CustomerService:
    """Müşteri iş mantığını, önbelleği ve ML tahmin akışını yöneten servis."""

    def __init__(
        self,
        repository: CustomerRepository,
        cache: RedisCacheClient,
        churn_service: ChurnService
    ):
        # Bağımlılıkları Constructor Injection ile alıyoruz (Test edilebilir ve esnek yapı)
        self.repository = repository
        self.cache = cache
        self.churn_service = churn_service

    def _calculate_age(self, dob: date) -> int:
        """Doğum tarihinden bugünkü tam yaşı hesaplar."""
        today = date.today()
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def _map_row_to_dto(self, row: Dict, data_source: str = "PostgreSQL") -> CustomerResponseDTO:
        """Veritabanı satırını (dict) standart CustomerResponseDTO nesnesine dönüştürür."""
        latest_pred = None
        if row.get("predicted_churn") is not None and row.get("churn_probability") is not None:
            prob = float(row["churn_probability"])
            latest_pred = PredictionSummaryDTO(
                predicted_churn=bool(row["predicted_churn"]),
                churn_probability=round(prob, 4),
                risk_percentage=round(prob * 100, 2),
                risk_level=self.churn_service.classify_risk_level(prob),
                model_version=row.get("model_version") or "Unknown",
                prediction_date=row.get("prediction_date"),
            )

        return CustomerResponseDTO(
            customer_id=int(row["customer_id"]),
            tc_no=str(row["tc_no"]),
            first_name=str(row["first_name"]),
            last_name=str(row["last_name"]),
            gender=str(row["gender"]),
            date_of_birth=str(row["date_of_birth"]),
            age=int(row["age"]),
            city=str(row["city"]),
            credit_score=int(row["credit_score"]),
            balance=float(row["balance"]),
            tenure=int(row["tenure"]),
            num_of_products=int(row["num_of_products"]),
            has_credit_card=bool(row["has_credit_card"]),
            is_active_member=bool(row["is_active_member"]),
            estimated_salary=float(row["estimated_salary"]),
            is_churned=bool(row["is_churned"]),
            latest_prediction=latest_pred,
            data_source=data_source,
        )

    def lookup_customer(
        self, tc_no: Optional[str] = None, customer_id: Optional[int] = None
    ) -> CustomerResponseDTO:
        """
        T.C. Kimlik No veya Müşteri ID ile tekil müşteri ve EN SON tahminini getirir.
        1. Önce Redis Cache'e bakar (Cache HIT -> ~1 ms).
        2. Bulamazsa (Cache MISS veya Redis kapalıysa) PostgreSQL'den çeker ve Cache'e yazar.
        """
        if not tc_no and customer_id is None:
            raise BusinessValidationError("Arama yapmak için T.C. Kimlik No veya Müşteri ID bilgilerinden birini girmelisiniz.")

        cache_key = f"customer:tc:{tc_no}" if tc_no else f"customer:id:{customer_id}"

        # 1. Önbellek (Cache) Kontrolü
        cached_dict = self.cache.get_json(cache_key)
        if cached_dict is not None:
            cached_dict["data_source"] = "Redis Cache"
            return CustomerResponseDTO(**cached_dict)

        # 2. Veritabanı Sorgusu (Fallback veya Cache MISS)
        row = (
            self.repository.get_customer_by_tc(tc_no)
            if tc_no
            else self.repository.get_customer_by_id(customer_id)
        )
        if row is None:
            raise CustomerNotFoundError()

        dto = self._map_row_to_dto(row, data_source="PostgreSQL")

        # 3. Sonucu gelecek sorgular için her iki anahtarla (ID ve TC) Redis'e yaz
        payload = dto.model_dump()
        self.cache.set_json(f"customer:id:{dto.customer_id}", payload)
        self.cache.set_json(f"customer:tc:{dto.tc_no}", payload)

        return dto

    def create_customer(self, dto: CustomerCreateRequestDTO) -> CustomerCreateResponseDTO:
        """
        Yeni müşteri kaydı açar, anlık XGBoost tahmini üretir ve
        üç tabloya (customers, customer_accounts, churn_predictions) tek transaction'da kaydeder.
        """
        age = self._calculate_age(dto.date_of_birth)

        # 1. Model için özellik sözlüğü oluştur ve anlık tahmin al
        ml_input = {
            "gender": dto.gender,
            "city": dto.city,
            "age": age,
            "credit_score": dto.credit_score,
            "balance": dto.balance,
            "tenure": dto.tenure,
            "num_of_products": dto.num_of_products,
            "is_active_member": dto.is_active_member,
            "estimated_salary": dto.estimated_salary,
        }
        prediction = self.churn_service.predict_for_customer(ml_input)

        # 2. Repository için tablo verilerini hazırla
        customer_data = {
            "tc_no": dto.tc_no,
            "first_name": dto.first_name,
            "last_name": dto.last_name,
            "gender": dto.gender,
            "date_of_birth": dto.date_of_birth,
            "city": dto.city,
        }
        account_data = {
            "credit_score": dto.credit_score,
            "balance": dto.balance,
            "tenure": dto.tenure,
            "num_of_products": dto.num_of_products,
            "has_credit_card": dto.has_credit_card,
            "is_active_member": dto.is_active_member,
            "estimated_salary": dto.estimated_salary,
        }
        prediction_data = {
            "predicted_churn": prediction["predicted_churn"],
            "churn_probability": prediction["churn_probability"],
            "model_version": prediction["model_version"],
        }

        # 3. ACID Transaction içinde veritabanına kaydet
        new_id = self.repository.create_customer_with_prediction(
            customer_data, account_data, prediction_data
        )

        # 4. Kaydedilen güncel veriyi DB'den çekip yanıt DTO'su olarak döndür
        saved_row = self.repository.get_customer_by_id(new_id)
        saved_dto = self._map_row_to_dto(saved_row, data_source="PostgreSQL")

        return CustomerCreateResponseDTO(
            message="Müşteri kaydı ve ilk yapay zeka churn tahmini başarıyla oluşturuldu.",
            customer=saved_dto,
        )

    def update_customer(self, customer_id: int, dto: CustomerUpdateRequestDTO) -> CustomerUpdateResponseDTO:
        """
        Mevcut müşterinin bilgilerini günceller, SADECE bu müşteri için XGBoost modelini
        yeniden çalıştırır, eski tahminleri silmeden yeni satır olarak tarihçeye ekler ve Cache'i temizler.
        """
        # 1. Mevcut müşteriyi bul (yoksa 404 fırlat)
        existing_row = self.repository.get_customer_by_id(customer_id)
        if existing_row is None:
            raise CustomerNotFoundError(f"Güncellenecek müşteri (ID: {customer_id}) bulunamadı.")

        # 2. Güncellenen alanları ayır ve mevcut bilgilerle birleştirerek ML girdisini hazırla
        update_dict = dto.model_dump(exclude_none=True)
        city_update = update_dict.pop("city", None)

        merged_for_ml = {
            "gender": existing_row["gender"],
            "city": city_update if city_update is not None else existing_row["city"],
            "age": existing_row["age"],
            "credit_score": update_dict.get("credit_score", existing_row["credit_score"]),
            "balance": update_dict.get("balance", existing_row["balance"]),
            "tenure": update_dict.get("tenure", existing_row["tenure"]),
            "num_of_products": update_dict.get("num_of_products", existing_row["num_of_products"]),
            "is_active_member": update_dict.get("is_active_member", existing_row["is_active_member"]),
            "estimated_salary": update_dict.get("estimated_salary", existing_row["estimated_salary"]),
        }

        # 3. SADECE bu 1 müşteri için yapay zeka tahminini yeniden hesapla (~2 ms)
        new_prediction = self.churn_service.predict_for_customer(merged_for_ml)
        prediction_data = {
            "predicted_churn": new_prediction["predicted_churn"],
            "churn_probability": new_prediction["churn_probability"],
            "model_version": new_prediction["model_version"],
        }

        # 4. ACID Transaction ile hesap güncellemesini ve yeni tahmin kaydını DB'ye yaz
        self.repository.update_customer_and_insert_prediction(
            customer_id=customer_id,
            city_update=city_update,
            account_updates=update_dict,
            prediction_data=prediction_data,
        )

        # 5. Cache Invalidation: Eski verilerin önbellekten dönmesini engelle
        self.cache.invalidate_customer(customer_id=customer_id, tc_no=existing_row["tc_no"])

        # 6. Güncel veriyi döndür
        updated_row = self.repository.get_customer_by_id(customer_id)
        updated_dto = self._map_row_to_dto(updated_row, data_source="PostgreSQL")

        return CustomerUpdateResponseDTO(
            message="Müşteri bilgileri güncellendi ve yeni churn riski tarihçeye eklendi.",
            customer=updated_dto,
        )

    def delete_customer(self, customer_id: int) -> CustomerDeleteResponseDTO:
        """Müşteriyi veritabanından kalıcı olarak siler (CASCADE ile hesap ve tahminleri de siler) ve Cache'i temizler."""
        deleted = self.repository.delete_customer(customer_id)
        if deleted is None:
            raise CustomerNotFoundError(f"Silinecek müşteri (ID: {customer_id}) bulunamadı.")

        # Silinen müşteriyi Redis'ten de temizle
        self.cache.invalidate_customer(customer_id=deleted["customer_id"], tc_no=deleted["tc_no"])

        return CustomerDeleteResponseDTO(
            message="Müşteri ve ilişkili tüm hesap/tahmin kayıtları başarıyla silindi.",
            deleted_customer_id=deleted["customer_id"],
            tc_no=deleted["tc_no"],
        )

    def get_prediction_history(
        self, customer_id: int, page: int = 1, limit: int = 10
    ) -> PredictionHistoryResponseDTO:
        """Bir müşterinin zaman içindeki geçmiş churn tahmin kayıtlarını sayfalamalı (Paging) döndürür."""
        if page < 1:
            raise BusinessValidationError("Sayfa numarası en az 1 olmalıdır.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Sayfa başına kayıt sayısı 1 ile 100 arasında olmalıdır.")

        customer = self.repository.get_customer_by_id(customer_id)
        if customer is None:
            raise CustomerNotFoundError(f"Müşteri (ID: {customer_id}) bulunamadı.")

        rows, total_count = self.repository.get_prediction_history(customer_id, page=page, limit=limit)
        total_pages = math.ceil(total_count / limit) if total_count > 0 else 1

        history_items = [
            PredictionHistoryItemDTO(
                prediction_id=int(r["prediction_id"]),
                predicted_churn=bool(r["predicted_churn"]),
                churn_probability=round(float(r["churn_probability"]), 4),
                risk_percentage=round(float(r["churn_probability"]) * 100, 2),
                model_version=str(r["model_version"]),
                prediction_date=str(r["prediction_date"]),
            )
            for r in rows
        ]

        return PredictionHistoryResponseDTO(
            customer_id=int(customer["customer_id"]),
            tc_no=str(customer["tc_no"]),
            full_name=f"{customer['first_name']} {customer['last_name']}",
            page=page,
            limit=limit,
            total_records=total_count,
            total_pages=total_pages,
            history=history_items,
        )

    def get_risky_customers(
        self, page: int = 1, limit: int = 50
    ) -> PaginatedRiskyCustomersResponseDTO:
        """Sayfalamalı (Paging) en riskli müşteriler listesini döndürür."""
        if page < 1:
            raise BusinessValidationError("Sayfa numarası en az 1 olmalıdır.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Sayfa başına kayıt sayısı 1 ile 100 arasında olmalıdır.")

        rows, total_count = self.repository.get_risky_customers_paginated(page=page, limit=limit)
        total_pages = math.ceil(total_count / limit) if total_count > 0 else 1

        items = [
            RiskyCustomerItemDTO(
                customer_id=int(r["customer_id"]),
                tc_no=str(r["tc_no"]),
                full_name=str(r["full_name"]),
                city=str(r["city"]),
                age=int(r["age"]),
                balance=float(r["balance"]),
                credit_score=int(r["credit_score"]),
                num_of_products=int(r["num_of_products"]),
                is_active_member=bool(r["is_active_member"]),
                churn_probability=round(float(r["churn_probability"]), 4),
                risk_percentage=round(float(r["churn_probability"]) * 100, 2),
                prediction_date=str(r["prediction_date"]),
            )
            for r in rows
        ]

        return PaginatedRiskyCustomersResponseDTO(
            page=page,
            limit=limit,
            total_count=total_count,
            total_pages=total_pages,
            items=items,
        )

    def get_all_customers(
        self,
        page: int = 1,
        limit: int = 50,
        min_risk: Optional[float] = None,
        max_risk: Optional[float] = None,
        risk_level: Optional[str] = None,
    ) -> PaginatedCustomersResponseDTO:
        """Sayfalamalı (Paging), opsiyonel risk seviyesi ve risk aralığı filtreli tüm müşteriler listesini döndürür."""
        if page < 1:
            raise BusinessValidationError("Sayfa numarası en az 1 olmalıdır.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Sayfa başına kayıt sayısı 1 ile 100 arasında olmalıdır.")
        if min_risk is not None and (min_risk < 0.0 or min_risk > 1.0):
            raise BusinessValidationError("Minimum risk olasılığı 0.0 ile 1.0 arasında olmalıdır.")
        if max_risk is not None and (max_risk < 0.0 or max_risk > 1.0):
            raise BusinessValidationError("Maksimum risk olasılığı 0.0 ile 1.0 arasında olmalıdır.")
        if min_risk is not None and max_risk is not None and min_risk > max_risk:
            raise BusinessValidationError("Minimum risk değeri maksimum risk değerinden büyük olamaz.")

        rows, total_count = self.repository.get_all_customers_paginated(
            page=page,
            limit=limit,
            min_risk=min_risk,
            max_risk=max_risk,
            risk_level=risk_level,
            risk_threshold=self.churn_service.threshold,
        )
        total_pages = math.ceil(total_count / limit) if total_count > 0 else 1

        items = []
        for r in rows:
            raw_prob = r.get("churn_probability")
            prob = round(float(raw_prob), 4) if raw_prob is not None else None
            risk_pct = round(float(raw_prob) * 100, 2) if raw_prob is not None else None

            items.append(
                CustomerListItemDTO(
                    customer_id=int(r["customer_id"]),
                    tc_no=str(r["tc_no"]),
                    full_name=str(r["full_name"]),
                    gender=str(r["gender"]),
                    city=str(r["city"]),
                    age=int(r["age"]),
                    balance=float(r["balance"]),
                    credit_score=int(r["credit_score"]),
                    num_of_products=int(r["num_of_products"]),
                    is_active_member=bool(r["is_active_member"]),
                    predicted_churn=bool(r["predicted_churn"]) if r.get("predicted_churn") is not None else None,
                    churn_probability=prob,
                    risk_percentage=risk_pct,
                    prediction_date=str(r["prediction_date"]) if r.get("prediction_date") is not None else None,
                )
            )

        return PaginatedCustomersResponseDTO(
            page=page,
            limit=limit,
            total_count=total_count,
            total_pages=total_pages,
            items=items,
        )

    def rescore_customer(self, customer_id: int) -> CustomerUpdateResponseDTO:
        """
        POST /api/customers/<id>/predict:
        Mevcut müşterinin güncel veritabanı bilgilerini (ör. değişen yaşı) kullanarak
        XGBoost modelini yeniden çalıştırır, tarihçeye yeni satır ekler ve Cache'i temizler.
        """
        existing_row = self.repository.get_customer_by_id(customer_id)
        if existing_row is None:
            raise CustomerNotFoundError(f"Tahmin üretilecek müşteri (ID: {customer_id}) bulunamadı.")

        ml_input = {
            "gender": existing_row["gender"],
            "city": existing_row["city"],
            "age": existing_row["age"],
            "credit_score": existing_row["credit_score"],
            "balance": existing_row["balance"],
            "tenure": existing_row["tenure"],
            "num_of_products": existing_row["num_of_products"],
            "is_active_member": existing_row["is_active_member"],
            "estimated_salary": existing_row["estimated_salary"],
        }
        new_prediction = self.churn_service.predict_for_customer(ml_input)
        prediction_data = {
            "predicted_churn": new_prediction["predicted_churn"],
            "churn_probability": new_prediction["churn_probability"],
            "model_version": new_prediction["model_version"],
        }

        self.repository.insert_prediction(customer_id=customer_id, prediction_data=prediction_data)
        self.cache.invalidate_customer(customer_id=customer_id, tc_no=existing_row["tc_no"])

        updated_row = self.repository.get_customer_by_id(customer_id)
        updated_dto = self._map_row_to_dto(updated_row, data_source="PostgreSQL")

        return CustomerUpdateResponseDTO(
            message="Müşteri için güncel churn tahmini hesaplandı ve tarihçeye eklendi.",
            customer=updated_dto,
        )

    def rescore_all_customers(self) -> BatchPredictionResponseDTO:
        """
        POST /api/customers/predict-all:
        Veritabanındaki tüm müşterileri mevcut yaşı ve finansal profiliyle toplu
        skorlar, yeni dönem tahminlerini tarihçeye ekler ve tüm önbelleği temizler.
        """
        t0 = time.monotonic()
        rows = self.repository.get_all_customers_for_scoring()
        if not rows:
            return BatchPredictionResponseDTO(
                message="Skorlanacak müşteri kaydı bulunamadı.",
                total_scored=0,
                risky_count=0,
                model_version=MODEL_VERSION,
                duration_seconds=round(time.monotonic() - t0, 2),
            )

        customers_df = pd.DataFrame(rows)
        predictions = self.churn_service.predict_batch(customers_df)
        self.repository.bulk_insert_predictions(predictions)
        self.cache.invalidate_all_customers()

        risky_count = sum(1 for p in predictions if p["predicted_churn"])
        duration = round(time.monotonic() - t0, 2)

        return BatchPredictionResponseDTO(
            message=f"{len(predictions)} müşteri başarıyla yeniden skorlandı.",
            total_scored=len(predictions),
            risky_count=risky_count,
            model_version=MODEL_VERSION,
            duration_seconds=duration,
        )
