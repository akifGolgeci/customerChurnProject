"""
==============================================================================
VERİ ERİŞİM KATMANI - REPOSITORY (repositories/customer_repository.py)
==============================================================================
Spring Boot'taki JpaRepository / @Repository katmanının Python karşılığıdır.
HTTP, DTO veya Yapay Zeka (ML) mantığını hiç bilmez; tek görevi PostgreSQL ile
güvenli, parametrik (SQL Injection korumalı) ve ACID Transaction uyumlu
SQL sorguları çalıştırmaktır.
==============================================================================
"""

from typing import Dict, List, Optional, Tuple
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from src.exceptions.exceptions import DatabaseOperationError, DuplicateTcNoError
from src.config.logger import get_logger

logger = get_logger(__name__)

# Müşteri profili + Hesap + En son tahmin bilgisini çeken ortak SQL şablonu
# NOT: Tahmin kaydı henüz olmayan müşterilerin de dönebilmesi için LEFT JOIN kullanılır.
CUSTOMER_PROFILE_BASE_SQL = """
SELECT
    c.customer_id,
    c.tc_no,
    c.first_name,
    c.last_name,
    c.gender,
    c.date_of_birth::TEXT AS date_of_birth,
    EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
    c.city,
    a.credit_score,
    a.balance::FLOAT AS balance,
    a.tenure,
    a.num_of_products,
    a.has_credit_card,
    a.is_active_member,
    a.estimated_salary::FLOAT AS estimated_salary,
    a.is_churned,
    p.predicted_churn,
    p.churn_probability::FLOAT AS churn_probability,
    p.model_version,
    p.prediction_date::TEXT AS prediction_date
FROM customers c
JOIN customer_accounts a ON c.customer_id = a.customer_id
LEFT JOIN LATERAL (
    SELECT predicted_churn, churn_probability, model_version, prediction_date
    FROM churn_predictions
    WHERE customer_id = c.customer_id
    ORDER BY prediction_date DESC, prediction_id DESC
    LIMIT 1
) p ON TRUE
"""


class CustomerRepository:
    """PostgreSQL veritabanı işlemlerini Connection Pool üzerinden yönetir."""

    def __init__(self, engine: Engine):
        # Singleton bağlantı havuzunu (get_db_engine) Constructor Injection ile alıyoruz
        self.engine = engine

    def check_health(self) -> bool:
        """Sistem sağlık kontrolü (/api/health) için PostgreSQL'e basit bir SELECT 1 atar."""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1;"))
            return True
        except SQLAlchemyError as exc:
            logger.error(f"PostgreSQL sağlık kontrolü başarısız: {exc}")
            return False

    def get_customer_by_tc(self, tc_no: str) -> Optional[Dict]:
        """T.C. Kimlik Numarasına göre müşteri profilini ve EN SON tarihli churn tahminini getirir."""
        query = text(CUSTOMER_PROFILE_BASE_SQL + " WHERE c.tc_no = :tc_no;")
        try:
            with self.engine.connect() as conn:
                row = conn.execute(query, {"tc_no": tc_no}).mappings().first()
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"T.C. ile müşteri okuma hatası: {exc}")
            raise DatabaseOperationError()

    def get_customer_by_id(self, customer_id: int) -> Optional[Dict]:
        """Müşteri ID'sine göre müşteri profilini ve EN SON tarihli churn tahminini getirir."""
        query = text(CUSTOMER_PROFILE_BASE_SQL + " WHERE c.customer_id = :customer_id;")
        try:
            with self.engine.connect() as conn:
                row = conn.execute(query, {"customer_id": customer_id}).mappings().first()
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"ID ile müşteri okuma hatası: {exc}")
            raise DatabaseOperationError()

    def get_prediction_history(
        self, customer_id: int, page: int = 1, limit: int = 10
    ) -> Tuple[List[Dict], int]:
        """Belirli bir müşteriye ait geçmiş tahmin kayıtlarını sayfalamalı (en yeniden en eskiye) döndürür."""
        offset = (page - 1) * limit
        count_query = text("""
            SELECT COUNT(*)
            FROM churn_predictions
            WHERE customer_id = :customer_id;
        """)
        data_query = text("""
            SELECT
                prediction_id,
                predicted_churn,
                churn_probability::FLOAT AS churn_probability,
                model_version,
                prediction_date::TEXT AS prediction_date
            FROM churn_predictions
            WHERE customer_id = :customer_id
            ORDER BY prediction_date DESC, prediction_id DESC
            LIMIT :limit OFFSET :offset;
        """)
        try:
            with self.engine.connect() as conn:
                total_count = conn.execute(count_query, {"customer_id": customer_id}).scalar() or 0
                rows = conn.execute(
                    data_query,
                    {"customer_id": customer_id, "limit": limit, "offset": offset},
                ).mappings().all()
                return [dict(r) for r in rows], int(total_count)
        except SQLAlchemyError as exc:
            logger.error(f"Tahmin tarihçesi okuma hatası: {exc}")
            raise DatabaseOperationError()

    def get_risky_customers_paginated(
        self, page: int = 1, limit: int = 50
    ) -> Tuple[List[Dict], int]:
        """
        Her müşterinin SADECE en son tarihli tahminini baz alarak riskli olanları sayfalar (Paging).
        CTE + DISTINCT ON kullanarak eski riskli kayıtların listeye sızmasını kesinlikle önler.
        """
        offset = (page - 1) * limit

        # 1. CTE (Common Table Expression) önce her müşteri için en son tarihli tahmini ayırır,
        #    ardından dışarıda predicted_churn = TRUE filtresini uygular.
        base_cte = """
            WITH latest_predictions AS (
                SELECT DISTINCT ON (customer_id)
                    customer_id,
                    predicted_churn,
                    churn_probability,
                    prediction_date
                FROM churn_predictions
                ORDER BY customer_id, prediction_date DESC, prediction_id DESC
            )
        """

        count_query = text(base_cte + """
            SELECT COUNT(*)
            FROM latest_predictions p
            WHERE p.predicted_churn = TRUE;
        """)

        data_query = text(base_cte + """
            SELECT
                c.customer_id,
                c.tc_no,
                c.first_name || ' ' || c.last_name AS full_name,
                c.city,
                EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
                a.balance::FLOAT AS balance,
                a.credit_score,
                a.num_of_products,
                a.is_active_member,
                p.churn_probability::FLOAT AS churn_probability,
                p.prediction_date::TEXT AS prediction_date
            FROM customers c
            JOIN customer_accounts a ON c.customer_id = a.customer_id
            JOIN latest_predictions p ON c.customer_id = p.customer_id
            WHERE p.predicted_churn = TRUE
            ORDER BY p.churn_probability DESC, c.customer_id ASC
            LIMIT :limit OFFSET :offset;
        """)

        params = {"limit": limit, "offset": offset}
        try:
            with self.engine.connect() as conn:
                total_count = conn.execute(count_query).scalar() or 0
                rows = conn.execute(data_query, params).mappings().all()
                return [dict(r) for r in rows], int(total_count)
        except SQLAlchemyError as exc:
            logger.error(f"Sayfalamalı riskli müşteri listesi hatası: {exc}")
            raise DatabaseOperationError()

    def get_all_customers_paginated(
        self,
        page: int = 1,
        limit: int = 50,
        min_risk: Optional[float] = None,
        max_risk: Optional[float] = None,
        risk_level: Optional[str] = None,
        risk_threshold: Optional[float] = None,
    ) -> Tuple[List[Dict], int]:
        """
        Tüm müşterileri ve varsa en son tarihli churn tahminlerini sayfalamalı (Paging) döndürür.
        Opsiyonel olarak risk_level ('low'/'medium'/'high') ve min_risk / max_risk aralığı birlikte uygulanabilir.
        """
        offset = (page - 1) * limit

        # Risk filtresi yoksa önce 50 müşteriyi çekip sadece onlar için LATERAL JOIN çalıştır (maksimum hız)
        if min_risk is None and max_risk is None and risk_level is None:
            count_query = text("SELECT COUNT(*) FROM customers;")
            data_query = text("""
                WITH paged_customers AS (
                    SELECT customer_id, tc_no, first_name, last_name, gender, date_of_birth, city
                    FROM customers
                    ORDER BY customer_id ASC
                    LIMIT :limit OFFSET :offset
                )
                SELECT
                    c.customer_id,
                    c.tc_no,
                    c.first_name || ' ' || c.last_name AS full_name,
                    c.gender,
                    c.city,
                    EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
                    a.balance::FLOAT AS balance,
                    a.credit_score,
                    a.num_of_products,
                    a.is_active_member,
                    p.predicted_churn,
                    p.churn_probability::FLOAT AS churn_probability,
                    p.prediction_date::TEXT AS prediction_date
                FROM paged_customers c
                JOIN customer_accounts a ON c.customer_id = a.customer_id
                LEFT JOIN LATERAL (
                    SELECT predicted_churn, churn_probability, prediction_date
                    FROM churn_predictions
                    WHERE customer_id = c.customer_id
                    ORDER BY prediction_date DESC, prediction_id DESC
                    LIMIT 1
                ) p ON TRUE
                ORDER BY c.customer_id ASC;
            """)
            try:
                with self.engine.connect() as conn:
                    total_count = conn.execute(count_query).scalar() or 0
                    rows = conn.execute(data_query, {"limit": limit, "offset": offset}).mappings().all()
                    return [dict(r) for r in rows], int(total_count)
            except SQLAlchemyError as exc:
                logger.error(f"Sayfalamalı tüm müşteriler listesi hatası: {exc}")
                raise DatabaseOperationError()

        # Risk seviyesi ve/veya risk aralığı girilmişse: en son tahmin üzerinden koşulları AND ile birleştir
        conditions = []
        filter_params = {}
        if risk_level == "high":
            threshold_val = float(risk_threshold if risk_threshold is not None else 0.5)
            conditions.append("p.churn_probability >= :risk_threshold")
            filter_params["risk_threshold"] = threshold_val
        elif risk_level == "medium":
            threshold_val = float(risk_threshold if risk_threshold is not None else 0.5)
            conditions.append("p.churn_probability >= 0.35 AND p.churn_probability < :risk_threshold")
            filter_params["risk_threshold"] = threshold_val
        elif risk_level == "low":
            conditions.append("p.churn_probability < 0.35")

        if min_risk is not None:
            conditions.append("p.churn_probability >= :min_risk")
            filter_params["min_risk"] = min_risk
        if max_risk is not None:
            conditions.append("p.churn_probability <= :max_risk")
            filter_params["max_risk"] = max_risk

        where_clause = "WHERE " + " AND ".join(conditions)
        base_cte = """
            WITH latest_predictions AS (
                SELECT DISTINCT ON (customer_id)
                    customer_id,
                    predicted_churn,
                    churn_probability,
                    prediction_date
                FROM churn_predictions
                ORDER BY customer_id, prediction_date DESC, prediction_id DESC
            )
        """

        count_query = text(base_cte + f"""
            SELECT COUNT(*)
            FROM latest_predictions p
            {where_clause};
        """)

        data_query = text(base_cte + f"""
            SELECT
                c.customer_id,
                c.tc_no,
                c.first_name || ' ' || c.last_name AS full_name,
                c.gender,
                c.city,
                EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
                a.balance::FLOAT AS balance,
                a.credit_score,
                a.num_of_products,
                a.is_active_member,
                p.predicted_churn,
                p.churn_probability::FLOAT AS churn_probability,
                p.prediction_date::TEXT AS prediction_date
            FROM customers c
            JOIN customer_accounts a ON c.customer_id = a.customer_id
            JOIN latest_predictions p ON c.customer_id = p.customer_id
            {where_clause}
            ORDER BY p.churn_probability DESC, c.customer_id ASC
            LIMIT :limit OFFSET :offset;
        """)

        try:
            with self.engine.connect() as conn:
                total_count = conn.execute(count_query, filter_params).scalar() or 0
                rows = conn.execute(
                    data_query, {**filter_params, "limit": limit, "offset": offset}
                ).mappings().all()
                return [dict(r) for r in rows], int(total_count)
        except SQLAlchemyError as exc:
            logger.error(f"Risk aralıklı müşteri listesi hatası: {exc}")
            raise DatabaseOperationError()

    def create_customer_with_prediction(
        self, customer_data: Dict, account_data: Dict, prediction_data: Dict
    ) -> int:
        """
        ACID Transaction: Yeni müşteriyi, hesap bilgilerini ve ilk yapay zeka tahminini
        tek bir atomik işlem içinde 3 tabloya birden yazar. Biri hata verirse hepsi geri alınır (ROLLBACK).
        """
        insert_customer_sql = text("""
            INSERT INTO customers (tc_no, first_name, last_name, gender, date_of_birth, city)
            VALUES (:tc_no, :first_name, :last_name, :gender, :date_of_birth, :city)
            RETURNING customer_id;
        """)

        insert_account_sql = text("""
            INSERT INTO customer_accounts (
                customer_id, credit_score, balance, tenure, num_of_products,
                has_credit_card, is_active_member, estimated_salary, is_churned
            )
            VALUES (
                :customer_id, :credit_score, :balance, :tenure, :num_of_products,
                :has_credit_card, :is_active_member, :estimated_salary, FALSE
            );
        """)

        insert_prediction_sql = text("""
            INSERT INTO churn_predictions (customer_id, predicted_churn, churn_probability, model_version)
            VALUES (:customer_id, :predicted_churn, :churn_probability, :model_version);
        """)

        try:
            with self.engine.begin() as conn:
                # 1. Müşteri kimliği oluştur ve yeni oluşan customer_id'yi al
                new_customer_id = conn.execute(insert_customer_sql, customer_data).scalar_one()

                # 2. Finansal hesap kaydını yeni customer_id ile ekle
                account_params = {**account_data, "customer_id": new_customer_id}
                conn.execute(insert_account_sql, account_params)

                # 3. İlk churn tahminini churn_predictions tablosuna kaydet
                pred_params = {**prediction_data, "customer_id": new_customer_id}
                conn.execute(insert_prediction_sql, pred_params)

                logger.info(f"Yeni müşteri (ID: {new_customer_id}) ve ilk churn tahmini tek transaction'da kaydedildi.")
                return int(new_customer_id)
        except IntegrityError as exc:
            # Aynı T.C. Kimlik Numarası veritabanında zaten varsa PostgreSQL IntegrityError fırlatır
            logger.warning(f"Mükerrer T.C. No girişimi engellendi: {customer_data.get('tc_no')} - {exc}")
            raise DuplicateTcNoError()
        except SQLAlchemyError as exc:
            logger.error(f"Yeni müşteri ekleme transaction hatası: {exc}")
            raise DatabaseOperationError()

    def update_customer_and_insert_prediction(
        self,
        customer_id: int,
        city_update: Optional[str],
        account_updates: Dict,
        prediction_data: Dict
    ) -> None:
        """
        ACID Transaction:
        1. Müşteri şehrini günceller (değiştiyse).
        2. Hesap tablosunda sadece gönderilen sütunları günceller.
        3. Eski tahminleri SİLMEDEN, sadece bu müşteri için yeni tarihçeli bir tahmin satırı ekler (INSERT).
        """
        try:
            with self.engine.begin() as conn:
                if city_update is not None:
                    conn.execute(
                        text("UPDATE customers SET city = :city WHERE customer_id = :customer_id;"),
                        {"city": city_update, "customer_id": customer_id}
                    )

                if account_updates:
                    # İzin verilen güvenli sütun listesi (SQL Injection koruması)
                    allowed_cols = {
                        "credit_score", "balance", "tenure", "num_of_products",
                        "has_credit_card", "is_active_member", "estimated_salary"
                    }
                    set_clauses = []
                    params = {"customer_id": customer_id}
                    for col, val in account_updates.items():
                        if col in allowed_cols:
                            set_clauses.append(f"{col} = :{col}")
                            params[col] = val

                    if set_clauses:
                        update_sql = text(f"UPDATE customer_accounts SET {', '.join(set_clauses)} WHERE customer_id = :customer_id;")
                        conn.execute(update_sql, params)

                # Güncellenen verilere göre hesaplanan yeni tahmini TARİHÇE olarak ekle
                insert_pred_sql = text("""
                    INSERT INTO churn_predictions (customer_id, predicted_churn, churn_probability, model_version)
                    VALUES (:customer_id, :predicted_churn, :churn_probability, :model_version);
                """)
                conn.execute(insert_pred_sql, {**prediction_data, "customer_id": customer_id})

                logger.info(f"Müşteri (ID: {customer_id}) güncellendi ve yeni tahmin tarihçesi eklendi.")
        except SQLAlchemyError as exc:
            logger.error(f"Müşteri güncelleme transaction hatası (ID: {customer_id}): {exc}")
            raise DatabaseOperationError()

    def delete_customer(self, customer_id: int) -> Optional[Dict]:
        """
        Müşteriyi veritabanından siler. Şemadaki ON DELETE CASCADE kuralı sayesinde
        müşteriye ait hesap ve geçmiş tahmin kayıtları da otomatik olarak temizlenir.
        """
        delete_sql = text("""
            DELETE FROM customers
            WHERE customer_id = :customer_id
            RETURNING customer_id, tc_no;
        """)
        try:
            with self.engine.begin() as conn:
                row = conn.execute(delete_sql, {"customer_id": customer_id}).mappings().first()
                if row:
                    logger.info(f"Müşteri silindi -> ID: {customer_id}, TC: {row['tc_no']}")
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"Müşteri silme hatası (ID: {customer_id}): {exc}")
            raise DatabaseOperationError()

    def insert_prediction(self, customer_id: int, prediction_data: Dict) -> None:
        """Müşteri bilgileri değişmeden (isteğe bağlı) yeni tahmin satırını tarihçeye ekler."""
        insert_sql = text("""
            INSERT INTO churn_predictions (customer_id, predicted_churn, churn_probability, model_version)
            VALUES (:customer_id, :predicted_churn, :churn_probability, :model_version);
        """)
        try:
            with self.engine.begin() as conn:
                conn.execute(insert_sql, {**prediction_data, "customer_id": customer_id})
            logger.info(f"İsteğe bağlı yeni tahmin kaydedildi -> Müşteri ID: {customer_id}")
        except SQLAlchemyError as exc:
            logger.error(f"Tahmin kaydetme hatası (ID: {customer_id}): {exc}")
            raise DatabaseOperationError()

    def get_all_customers_for_scoring(self) -> List[Dict]:
        """Toplu ML skorlama için tüm müşterilerin model girdi sütunlarını getirir."""
        query = text("""
            SELECT
                c.customer_id,
                c.gender,
                c.city,
                EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
                a.credit_score,
                a.balance::FLOAT AS balance,
                a.tenure,
                a.num_of_products,
                a.is_active_member,
                a.estimated_salary::FLOAT AS estimated_salary
            FROM customers c
            JOIN customer_accounts a ON c.customer_id = a.customer_id
            ORDER BY c.customer_id ASC;
        """)
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(query).mappings().all()
                return [dict(r) for r in rows]
        except SQLAlchemyError as exc:
            logger.error(f"Toplu skorlama verisi okuma hatası: {exc}")
            raise DatabaseOperationError()

    def bulk_insert_predictions(self, predictions: List[Dict]) -> int:
        """Toplu skorlanan tüm müşterilerin tahminlerini tek ACID transaction'da ekler."""
        if not predictions:
            return 0
        insert_sql = text("""
            INSERT INTO churn_predictions (customer_id, predicted_churn, churn_probability, model_version)
            VALUES (:customer_id, :predicted_churn, :churn_probability, :model_version);
        """)
        try:
            with self.engine.begin() as conn:
                conn.execute(insert_sql, predictions)
            logger.info(f"Toplu tahmin kaydı tamamlandı -> Eklenen satır: {len(predictions)}")
            return len(predictions)
        except SQLAlchemyError as exc:
            logger.error(f"Toplu tahmin yazma hatası: {exc}")
            raise DatabaseOperationError()
