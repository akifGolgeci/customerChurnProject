"""
==============================================================================
REFRESH TOKEN VERİ ERİŞİM KATMANI (src/repositories/refresh_token_repository.py)
==============================================================================
PostgreSQL `refresh_tokens` tablosu üzerinde ACID güvenceli token oluşturma,
doğrulama, tek kullanımlık rotasyon (Token Rotation) ve iptal (Revocation /
Logout) işlemlerini yönetir.

Güvenlik İlkeleri:
1. Ham token asla veritabanına yazılmaz; yalnızca `token_hash` (SHA-256) saklanır.
2. Yenileme sırasında eski token'ın iptali ile yeni token'ın eklenmesi tek
   `with self.engine.begin()` transaction bloğunda atomik olarak gerçekleşir.
3. Eşzamanlı yarış durumunda (`revoked = FALSE` şartı tutmazsa) yeni token
   eklenmez ve `None` dönülür; böylece Reuse Detection devreye girebilir.
==============================================================================
"""

from datetime import datetime
from typing import Dict, Optional

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from src.config.logger import get_logger
from src.exceptions.exceptions import DatabaseOperationError

logger = get_logger(__name__)


class RefreshTokenRepository:
    """`refresh_tokens` tablosu için ACID güvenli SQL erişim katmanı."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create_token(self, user_id: int, token_hash: str, expires_at: datetime) -> int:
        """Yeni Refresh Token özetini veritabanına yazar ve `token_id` döner."""
        query = text("""
            INSERT INTO refresh_tokens (user_id, token_hash, expires_at)
            VALUES (:user_id, :token_hash, :expires_at)
            RETURNING token_id;
        """)
        try:
            with self.engine.begin() as conn:
                token_id = conn.execute(
                    query,
                    {
                        "user_id": user_id,
                        "token_hash": token_hash,
                        "expires_at": expires_at,
                    },
                ).scalar_one()
                return int(token_id)
        except SQLAlchemyError as exc:
            logger.error(f"Refresh token kayıt hatası: {exc}")
            raise DatabaseOperationError()

    def get_by_hash(self, token_hash: str) -> Optional[Dict]:
        """SHA-256 özetine göre Refresh Token kaydını getirir."""
        query = text("""
            SELECT token_id, user_id, token_hash, expires_at, revoked, created_at
            FROM refresh_tokens
            WHERE token_hash = :token_hash;
        """)
        try:
            with self.engine.connect() as conn:
                row = conn.execute(query, {"token_hash": token_hash}).mappings().first()
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"Refresh token sorgulama hatası: {exc}")
            raise DatabaseOperationError()

    def rotate_token(
        self,
        old_token_id: int,
        user_id: int,
        new_token_hash: str,
        new_expires_at: datetime,
    ) -> Optional[int]:
        """
        Atomik Token Rotation:
        1. Eski token yalnızca hala aktifse (`revoked = FALSE`) iptal edilir.
        2. Eski token zaten iptal edilmişse (eşzamanlı yeniden kullanım) yeni token
           üretilmeden `None` dönülür.
        3. Yeni token aynı ACID transaction içinde eklenir.
        """
        revoke_old_sql = text("""
            UPDATE refresh_tokens
            SET revoked = TRUE
            WHERE token_id = :old_token_id AND revoked = FALSE
            RETURNING token_id;
        """)
        insert_new_sql = text("""
            INSERT INTO refresh_tokens (user_id, token_hash, expires_at)
            VALUES (:user_id, :new_token_hash, :new_expires_at)
            RETURNING token_id;
        """)
        try:
            with self.engine.begin() as conn:
                revoked_row = conn.execute(
                    revoke_old_sql, {"old_token_id": old_token_id}
                ).first()
                if revoked_row is None:
                    return None

                new_id = conn.execute(
                    insert_new_sql,
                    {
                        "user_id": user_id,
                        "new_token_hash": new_token_hash,
                        "new_expires_at": new_expires_at,
                    },
                ).scalar_one()
                return int(new_id)
        except SQLAlchemyError as exc:
            logger.error(f"Refresh token rotasyon hatası: {exc}")
            raise DatabaseOperationError()

    def revoke_by_hash(self, token_hash: str) -> bool:
        """Verilen Refresh Token'ı iptal eder (Logout veya süresi dolan token)."""
        query = text("""
            UPDATE refresh_tokens
            SET revoked = TRUE
            WHERE token_hash = :token_hash AND revoked = FALSE;
        """)
        try:
            with self.engine.begin() as conn:
                result = conn.execute(query, {"token_hash": token_hash})
                return bool(result.rowcount)
        except SQLAlchemyError as exc:
            logger.error(f"Refresh token iptal hatası: {exc}")
            raise DatabaseOperationError()

    def revoke_all_for_user(self, user_id: int) -> int:
        """
        Kullanıcıya ait tüm aktif Refresh Token'ları iptal eder.
        Token hırsızlığı / Reuse Detection tespit edildiğinde çağrılır.
        """
        query = text("""
            UPDATE refresh_tokens
            SET revoked = TRUE
            WHERE user_id = :user_id AND revoked = FALSE;
        """)
        try:
            with self.engine.begin() as conn:
                result = conn.execute(query, {"user_id": user_id})
                return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            logger.error(f"Kullanıcının tüm refresh tokenlarını iptal hatası: {exc}")
            raise DatabaseOperationError()

    def purge_expired_tokens(self) -> int:
        """Süresi dolmuş Refresh Token kayıtlarını veritabanından temizler."""
        query = text("""
            DELETE FROM refresh_tokens
            WHERE expires_at < CURRENT_TIMESTAMP;
        """)
        try:
            with self.engine.begin() as conn:
                result = conn.execute(query)
                return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            logger.error(f"Süresi dolmuş refresh token temizleme hatası: {exc}")
            raise DatabaseOperationError()
