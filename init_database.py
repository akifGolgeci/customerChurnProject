"""
==============================================================================
VERİTABANI KURULUM VE VERİ ZENGİNLEŞTİRME (DATA INGESTION & ENRICHMENT)
==============================================================================
Bu betik:
1. 3NF (Üçüncü Normal Form) standardına uygun 3 ilişkili tablo oluşturur:
   - customers: Müşteri kimlik ve demografik verileri (T.C. Kimlik No, İsim, Doğum Tarihi, Şehir).
   - customer_accounts: Finansal hesap verileri (Kredi skoru, Bakiye, Ürün adedi vb.).
   - churn_predictions: Yapay zeka modelinin üreteceği tahminlerin yazılacağı hedef tablo.
2. Kaggle Bank Churn veri setini indirir, Türkiye bankacılık standartlarına uyarlar:
   - 11 haneli benzersiz T.C. Kimlik Numaraları ve cinsiyete uygun Türkçe Ad/Soyad türetir.
   - Fransa, Almanya, İspanya ülkelerini İstanbul, Ankara, İzmir şehirlerine dönüştürür.
   - Doğum tarihini (date_of_birth) dinamik yaş hesabı için takvime uygun üretir.
   - Bakiye ve maaş verilerinde yuvarlama yapmadan kesme (truncation) uygular.
3. Verileri ilişkisel bütünlük (Foreign Key) ile PostgreSQL'e yazar.
==============================================================================
"""

import calendar
from datetime import date
import random
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from db_config import get_connection_string

# Türkçe İsim ve Soyisim Havuzları (Cinsiyete Göre Eşleşecek)
MALE_NAMES = [
    "Ahmet", "Mehmet", "Mustafa", "Ali", "Hüseyin", "Hasan", "İbrahim", "İsmail", "Osman", "Yusuf",
    "Ömer", "Murat", "Halil", "Süleyman", "Abdullah", "Mahmut", "Salih", "Recep", "Fatih", "Kadir",
    "Emre", "Hakan", "Burak", "Serkan", "Gökhan", "Volkan", "Onur", "Barış", "Can", "Kerem"
]

FEMALE_NAMES = [
    "Fatma", "Ayşe", "Emine", "Hatice", "Zeynep", "Elif", "Meryem", "Şerife", "Zehra", "Sultan",
    "Hanife", "Merve", "Havva", "Zeliha", "Esra", "Özlem", "Yasemin", "Hülya", "Derya", "Filiz",
    "Büşra", "Gülşen", "Ebru", "Seda", "Gamze", "Tuğba", "Pelin", "Ece", "Damla", "Gizem"
]

SURNAMES = [
    "Yılmaz", "Kaya", "Demir", "Çelik", "Şahin", "Yıldız", "Yıldırım", "Öztürk", "Aydın", "Özdemir",
    "Arslan", "Doğan", "Kılıç", "Aslan", "Çetin", "Kara", "Koç", "Kurt", "Özkan", "Şimşek",
    "Polat", "Özcan", "Korkmaz", "Çakır", "Erdoğan", "Yavuz", "Güler", "Güneş", "Aksoy", "Keser"
]

CITY_MAPPING = {
    "France": "İstanbul",
    "Germany": "Ankara",
    "Spain": "İzmir"
}

def create_database_schema(engine):
    """3NF uyumlu ilişkisel tablo şemalarını ve B-Tree indeksleri (varsa dokunmadan) oluşturur."""
    create_customers_table = """
    CREATE TABLE IF NOT EXISTS customers (
        customer_id SERIAL PRIMARY KEY,
        tc_no VARCHAR(11) UNIQUE NOT NULL,            -- 11 Haneli Benzersiz T.C. Kimlik No
        first_name VARCHAR(50) NOT NULL,              -- Müşteri Adı
        last_name VARCHAR(50) NOT NULL,               -- Müşteri Soyadı
        gender VARCHAR(10) NOT NULL,                  -- Cinsiyet (Male / Female)
        date_of_birth DATE NOT NULL,                  -- Doğum Tarihi (Dinamik yaş hesabı için)
        city VARCHAR(50) NOT NULL                     -- Yaşadığı Şehir (İstanbul, Ankara, İzmir)
    );
    """

    create_accounts_table = """
    CREATE TABLE IF NOT EXISTS customer_accounts (
        account_id SERIAL PRIMARY KEY,
        customer_id INT UNIQUE NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
        credit_score INT NOT NULL,                    -- Kredi Skoru (350 - 850)
        balance NUMERIC(12, 2) NOT NULL,              -- Hesap Bakiyesi
        tenure INT NOT NULL,                          -- Bankayla Çalıştığı Yıl Sayısı
        num_of_products INT NOT NULL,                 -- Kullandığı Ürün Adedi
        has_credit_card BOOLEAN NOT NULL,             -- Kredi Kartı Sahipliği (True / False)
        is_active_member BOOLEAN NOT NULL,            -- Aktif Hesap Kullanıcısı mı? (True / False)
        estimated_salary NUMERIC(12, 2) NOT NULL,     -- Tahmini Yıllık Gelir
        is_churned BOOLEAN NOT NULL                   -- Gerçek Durum (Terk Etti mi?)
    );
    """

    create_predictions_table = """
    CREATE TABLE IF NOT EXISTS churn_predictions (
        prediction_id SERIAL PRIMARY KEY,
        customer_id INT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
        predicted_churn BOOLEAN NOT NULL,             -- Modelin Tahmini (True / False)
        churn_probability NUMERIC(5, 4) NOT NULL,     -- Risk Olasılığı (0.0000 - 1.0000)
        model_version VARCHAR(50) NOT NULL,           -- Eğitilen Model Versiyonu
        prediction_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP -- Tahmin Zamanı (Audit Log)
    );
    """

    create_indexes_query = """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_tc_no ON customers(tc_no);
    CREATE INDEX IF NOT EXISTS idx_accounts_customer_id ON customer_accounts(customer_id);
    CREATE INDEX IF NOT EXISTS idx_accounts_is_churned ON customer_accounts(is_churned);
    CREATE INDEX IF NOT EXISTS idx_accounts_is_active ON customer_accounts(is_active_member);
    CREATE INDEX IF NOT EXISTS idx_predictions_customer_id ON churn_predictions(customer_id);
    CREATE INDEX IF NOT EXISTS idx_predictions_churn_prob ON churn_predictions(predicted_churn, churn_probability DESC);
    """

    with engine.begin() as connection:
        print("[*] Tablo şemaları kontrol ediliyor (IF NOT EXISTS)...")
        connection.execute(text(create_customers_table))
        connection.execute(text(create_accounts_table))
        connection.execute(text(create_predictions_table))
        
        # Eğer önceden 'national_id' olarak kalmışsa veri kaybetmeden 'tc_no' olarak yeniden adlandırıyoruz
        rename_col_query = """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns 
                WHERE table_name='customers' AND column_name='national_id'
            ) THEN
                ALTER TABLE customers RENAME COLUMN national_id TO tc_no;
            END IF;
        END $$;
        """
        connection.execute(text(rename_col_query))

        print("[*] B-Tree performans indeksleri kontrol ediliyor...")
        connection.execute(text(create_indexes_query))
    
    print("[+] Veritabanı şeması ve ilişkileri güvende ve hazır.")

def generate_unique_tc_numbers(count=10000, seed=42):
    """11 haneli, asla 0 ile başlamayan benzersiz T.C. Kimlik Numaraları üretir."""
    random.seed(seed)
    tc_numbers = set()
    while len(tc_numbers) < count:
        first_digit = str(random.randint(1, 9))
        remaining_digits = "".join([str(random.randint(0, 9)) for _ in range(10)])
        tc_numbers.add(first_digit + remaining_digits)
    return list(tc_numbers)

def load_and_enrich_data():
    """Kaggle veri setini indirip Türkiye bankacılık standartlarına göre zenginleştirir."""
    print("[*] Kaggle Bank Churn veri seti indiriliyor...")
    dataset_url = "https://raw.githubusercontent.com/selva86/datasets/master/Churn_Modelling.csv"
    df = pd.read_csv(dataset_url)
    total_rows = len(df)
    print(f"[+] Toplam {total_rows} satırlık orijinal veri başarıyla alındı.")

    random.seed(42)
    np.random.seed(42)

    # 1. 11 Haneli Benzersiz T.C. Kimlik Numaraları
    df['tc_no'] = generate_unique_tc_numbers(total_rows, seed=42)

    # 2. Cinsiyetle Uyumlu Türkçe Ad ve Soyad Üretimi
    first_names = []
    last_names = []
    for gender in df['Gender']:
        if gender == 'Female':
            first_names.append(random.choice(FEMALE_NAMES))
        else:
            first_names.append(random.choice(MALE_NAMES))
        last_names.append(random.choice(SURNAMES))

    df['first_name'] = first_names
    df['last_name'] = last_names

    # 3. Şehir Dönüşümü (France -> İstanbul, Germany -> Ankara, Spain -> İzmir)
    df['city'] = df['Geography'].map(CITY_MAPPING).fillna("İstanbul")

    # 4. Takvim Kurallarına Uygun Doğum Tarihi (date_of_birth) Türetimi
    current_year = date.today().year
    birth_dates = []
    for age in df['Age']:
        birth_year = current_year - int(age)
        birth_month = random.randint(1, 12)
        max_days = calendar.monthrange(birth_year, birth_month)[1]
        birth_day = random.randint(1, max_days)
        birth_dates.append(date(birth_year, birth_month, birth_day))
    df['date_of_birth'] = birth_dates

    # 5. Finansal Sayıları Yuvarlamadan Kesme (Truncation)
    df['balance'] = np.trunc(df['Balance'] * 100) / 100
    df['estimated_salary'] = np.trunc(df['EstimatedSalary'] * 100) / 100

    # 6. Boolean Dönüşümleri
    df['has_credit_card'] = df['HasCrCard'].astype(bool)
    df['is_active_member'] = df['IsActiveMember'].astype(bool)
    df['is_churned'] = df['Exited'].astype(bool)

    # Sütun İsimleri Standartlaştırma
    df['credit_score'] = df['CreditScore']
    df['tenure'] = df['Tenure']
    df['num_of_products'] = df['NumOfProducts']
    df['gender'] = df['Gender']

    return df

def insert_normalized_data(df, engine):
    """Zenginleştirilmiş veriyi 3NF standartlarında 'customers' ve 'customer_accounts' tablolarına aktarır."""
    print("[*] 1. Aşama: Müşteri kimlik bilgileri 'customers' tablosuna yazılıyor...")
    customers_df = df[['tc_no', 'first_name', 'last_name', 'gender', 'date_of_birth', 'city']].copy()
    customers_df.to_sql('customers', con=engine, if_exists='append', index=False)
    print("[+] 10.000 müşteri kimlik kaydı 'customers' tablosuna aktarıldı.")

    # Veritabanında otomatik oluşan customer_id değerlerini çekiyoruz
    with engine.connect() as conn:
        id_mapping = pd.read_sql(text("SELECT customer_id, tc_no FROM customers ORDER BY customer_id;"), con=conn)

    # customer_id'yi hesap tablosuna bağlıyoruz
    accounts_df = pd.merge(df, id_mapping, on='tc_no')
    accounts_df = accounts_df[[
        'customer_id', 'credit_score', 'balance', 'tenure', 'num_of_products',
        'has_credit_card', 'is_active_member', 'estimated_salary', 'is_churned'
    ]]

    print("[*] 2. Aşama: Finansal portföy bilgileri 'customer_accounts' tablosuna yazılıyor...")
    accounts_df.to_sql('customer_accounts', con=engine, if_exists='append', index=False)
    print("[+] 10.000 müşteri hesap kaydı 'customer_accounts' tablosuna başarıyla aktarıldı.")

if __name__ == "__main__":
    db_uri = get_connection_string()
    engine = create_engine(db_uri)

    # 1. 3NF Şema ve İndeksleri Kur (Varsa dokunmaz, sıfırdan kuruyorsa açar)
    create_database_schema(engine)

    # 2. Veritabanında mevcut veri olup olmadığını kontrol et
    with engine.connect() as conn:
        existing_count = conn.execute(text("SELECT COUNT(*) FROM customers;")).scalar()

    if existing_count and existing_count > 0:
        print(f"[+] Veritabanında zaten {existing_count} adet müşteri kaydı mevcut ve güvende. Tekrar indirilip yüklenmedi.")
    else:
        # Veri yoksa Kaggle'dan indir ve zenginleştirip yükle
        enriched_df = load_and_enrich_data()
        insert_normalized_data(enriched_df, engine)

    print("\n[V] MÜKEMMEL! 3NF Normalize Veritabanı Altyapısı Başarıyla Kuruldu.")
    print("    - 'customers' tablosu: Kimlik, T.C. No, Ad-Soyad, Şehir")
    print("    - 'customer_accounts' tablosu: Finansal veriler, Bakiye, Kredi Skoru")
    print("    - 'churn_predictions' tablosu: Yapay zeka tahminleri için hazır bekliyor.")
