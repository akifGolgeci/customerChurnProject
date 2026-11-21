# Veritabanı bağlantı ayarları (Docker PostgreSQL)
DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "user": "postgres",
    "password": "12345",
    "database": "churn_db"
}

def get_connection_string():
    """
    SQLAlchemy için gerekli olan PostgreSQL bağlantı adresini (URI) oluşturur.
    'postgresql+psycopg2://' belirterek Python'a kurulu olan 'psycopg2' sürücüsünü
    kullanmasını açıkça söylüyoruz.
    """
    return f"postgresql+psycopg2://{DB_CONFIG['user']}:{DB_CONFIG['password']}@{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
