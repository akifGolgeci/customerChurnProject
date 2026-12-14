"""
==============================================================================
KULLANICI VERİ ERİŞİM KATMANI (src/repositories/user_repository.py)
==============================================================================
PostgreSQL `users` tablosundan parametreli SQL ile kullanıcı kaydını okur.
==============================================================================
"""

from typing import Dict, Optional

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from src.config.logger import get_logger
from src.exceptions.exceptions import DatabaseOperationError

logger = get_logger(__name__)


class UserRepository:
    """`users` tablosu için güvenli SQL erişim katmanı."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def get_by_username(self, username: str) -> Optional[Dict]:
        """Kullanıcı adına göre kullanıcıyı (şifre hash'i ve rolü dahil) getirir."""
        query = text("""
            SELECT user_id, username, password_hash, role
            FROM users
            WHERE username = :username;
        """)
        try:
            with self.engine.connect() as conn:
                row = conn.execute(query, {"username": username}).mappings().first()
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"Kullanıcı okuma hatası: {exc}")
            raise DatabaseOperationError()

    def get_by_id(self, user_id: int) -> Optional[Dict]:
        """Kullanıcı ID'sine göre kullanıcıyı (şifre hash'i ve rolü dahil) getirir."""
        query = text("""
            SELECT user_id, username, password_hash, role
            FROM users
            WHERE user_id = :user_id;
        """)
        try:
            with self.engine.connect() as conn:
                row = conn.execute(query, {"user_id": user_id}).mappings().first()
                return dict(row) if row else None
        except SQLAlchemyError as exc:
            logger.error(f"Kullanıcı ID okuma hatası: {exc}")
            raise DatabaseOperationError()
