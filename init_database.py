"""
PROJE NOTLARI VE VERİTABANI MİMARİ KARARLARI:

1. "Neden 'age' yerine 'date_of_birth' saklıyoruz?"
   İlişkisel veritabanı kurallarına (3NF - Normalizasyon) göre zamanla değişen veriler (yaş gibi)
   tabloda doğrudan tutulmamalıdır; çünkü seneye bakıldığında veri bayatlar.
   Bu sebeple veritabanında 'date_of_birth' (Doğum Tarihi) saklanır ve sorgulama anında 
   PostgreSQL'in AGE(CURRENT_DATE, date_of_birth) fonksiyonuyla dinamik hesaplanır.

2. "Neden sadece 'is_churned' ve 'is_active_member' sütunlarına indeks koyduk?"
   Veritabanında her gereksiz indeks INSERT/UPDATE işlemlerini yavaşlatır.
   Bankacılık CRM ve pazarlama sistemlerinde en sık sorgulanan filtreler "terk edenler" ve
   "aktif olmayanlar" olduğu için sadece bu iki alana B-Tree indeks eklenmiştir.
   'customer_id' ise PRIMARY KEY olduğu için PostgreSQL tarafından otomatik indekslenir.

3. "random.seed(42) nedir ve neden 42?"
   Bilgisayarın ürettiği rastgele sayıların her çalıştırmada aynı çıkmasını sağlar (Tekrarlanabilirlik / Reproducibility).
   42 sayısı ise yazılım kültüründe (Otostopçunun Galaksi Rehberi) bir gelenektir; herhangi bir tamsayı da yazılabilir.

4.  df.to_sql('customers', con=engine, if_exists='append', index=False) kodun açıklaması
    index=False (Pandas'ın Kendi Sayacını Veritabanına Yazma!)"
    "to_sql fonksiyonunda neden 'replace' yerine 'append' kullandık?
   'replace' seçilseydi Pandas arka planda DROP TABLE komutu çalıştırarak veritabanındaki tabloyu,
   SERIAL PRIMARY KEY yapısını, NUMERIC veri tiplerini ve oluşturduğumuz B-Tree indekslerini
   tamamen yok eder ve yerine düz/sıradan bir tablo açardı.
   'append' kullanarak kendi tasarladığımız şemayı ve indeksleri koruyup verileri güvenle tabloya aktardık.

5. "Neden yuvarlama (round) yerine kesme (truncation) kullandık?"
   Finansal hesaplamalarda küsuratların yukarı yuvarlanıp haksız kazanç/kayıp oluşturmasını önlemek için
   sayılar yukarı yuvarlanmamış, virgülden sonraki ilk 2 basamak doğrudan kırpılarak (truncate) alınmıştır.

6. Kredi Skoru (Credit Score) Nedir ve İşimize Yarayacak mı?
    Makine öğrenmesi için bu bir altın madenidir (çok güçlü bir İpucu / Feature):
    -Düşük Skorlu Müşteriler: Banka bunlara kredi vermediğinde veya limitlerini düşürdüğünde küsüp bankayı
     terk edebilirler (churn = 1).
    -Yüksek Skorlu Müşteriler: Rakip bankalar bu kaliteli müşterileri kapmak için sürekli özel kampanyalar yapar.
     Müşteri daha iyi bir fırsat görünce bankayı değiştirebilir.
"""

from datetime import date
import calendar
import random
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from db_config import get_connection_string

def create_table_and_indexes(engine):
    """
    PostgreSQL üzerinde 'customers' tablosunu ve filtrelemeleri
    hızlandıran B-Tree indekslerini sıfırdan oluşturur.
    'age' yerine 3NF normalizasyon standardı olan 'date_of_birth DATE' kullanılır.
    """
    # Eğer önceden tablo varsa temiz bir başlangıç için siliyoruz
    drop_table_query = "DROP TABLE IF EXISTS customers CASCADE;"
    
    # 14 sütunlu müşteri tablosu şeması
    create_table_query = """
    CREATE TABLE customers (
        customer_id SERIAL PRIMARY KEY,          -- Otomatik artan benzersiz müşteri kimliği
        credit_score INT NOT NULL,               -- Kredi skoru (350 - 850)
        geography VARCHAR(50) NOT NULL,          -- Yaşadığı ülke (France, Spain, Germany)
        gender VARCHAR(10) NOT NULL,             -- Cinsiyet (Female, Male)
        date_of_birth DATE NOT NULL,             -- Doğum Tarihi (Yaş dinamik hesaplanacak)
        tenure INT NOT NULL,                     -- Bankayla çalıştığı yıl sayısı
        balance NUMERIC(12, 2) NOT NULL,         -- Hesap bakiyesi
        num_of_products INT NOT NULL,            -- Kullandığı banka ürün adedi
        has_credit_card BOOLEAN NOT NULL,        -- Kredi kartı var mı? (TRUE / FALSE)
        is_active_member BOOLEAN NOT NULL,       -- Hesabı aktif kullanıyor mu? (TRUE / FALSE)
        estimated_salary NUMERIC(12, 2) NOT NULL,-- Tahmini yıllık maaş
        is_churned BOOLEAN NOT NULL,             -- Gerçek durum: Bankayı terk etti mi? (TRUE / FALSE)
        predicted_churn BOOLEAN DEFAULT NULL,    -- Modelin tahmini (İki yönlü akışta güncellenecek)
        churn_probability NUMERIC(5, 4) DEFAULT NULL -- Modelin tahmin olasılığı (0.0000 - 1.0000)
    );
    """
    
    # İndeksler (Sorgu performansını artırmak için)
    create_index_query = """
    CREATE INDEX idx_customers_churn ON customers(is_churned);
    CREATE INDEX idx_customers_active_member ON customers(is_active_member);
    """
    
    with engine.begin() as connection:
        print("[*] PostgreSQL'de tablo şeması ve indeksler oluşturuluyor...")
        connection.execute(text(drop_table_query))
        connection.execute(text(create_table_query))
        connection.execute(text(create_index_query))
    print("[+] 'customers' tablosu ve indeksler başarıyla oluşturuldu.")

def load_kaggle_bank_data():
    """
    Kaggle'ın meşhur 'Bank Customer Churn' (Churn_Modelling.csv) veri setini
    indirir. 'Age' sütunundan gerçekçi 'date_of_birth' (Doğum Tarihi) türetir.
    Para değerlerini yuvarlamadan (round yapmadan) virgülden sonra 2 basamağa kırpar (truncation).
    """
    print("[*] Kaggle Bank Churn veri seti internet üzerinden indiriliyor...")
    dataset_url = "https://raw.githubusercontent.com/selva86/datasets/master/Churn_Modelling.csv"
    
    df = pd.read_csv(dataset_url)
    print(f"[+] Kaggle'dan toplam {len(df)} satırlık orijinal veri başarıyla çekildi.")

    # Model için gereksiz olan sütunları çıkarıyoruz
    columns_to_drop = ['RowNumber', 'CustomerId', 'Surname']
    df = df.drop(columns=[col for col in columns_to_drop if col in df.columns])

    # Günümüz yılına göre 'Age' sütunundan gerçekçi 'date_of_birth' türetiyoruz
    current_year = date.today().year
    random.seed(42)  # Tekrarlanabilirlik için sabit tohum
    
    birth_dates = []
    for customer_age in df['Age']:
        birth_year = current_year - int(customer_age)
        birth_month = random.randint(1, 12)
        
        # calendar.monthrange: İlgili yıl ve ayın kaç gün çektiğini tam olarak verir (28, 29, 30 veya 31)
        max_days_in_month = calendar.monthrange(birth_year, birth_month)[1]
        birth_day = random.randint(1, max_days_in_month)
        
        birth_dates.append(date(birth_year, birth_month, birth_day))

    df['date_of_birth'] = birth_dates
    df = df.drop(columns=['Age'])  # Artık statik 'Age' sütununa ihtiyacımız yok

    # Sütun isimlerini veritabanı şemamıza uygun olarak standart hale getiriyoruz
    rename_mapping = {
        'CreditScore': 'credit_score',
        'Geography': 'geography',
        'Gender': 'gender',
        'Tenure': 'tenure',
        'Balance': 'balance',
        'NumOfProducts': 'num_of_products',
        'HasCrCard': 'has_credit_card',
        'IsActiveMember': 'is_active_member',
        'EstimatedSalary': 'estimated_salary',
        'Exited': 'is_churned'
    }
    df = df.rename(columns=rename_mapping)

    # 0 ve 1 değerlerini PostgreSQL standardı olan BOOLEAN (True/False) tipine dönüştürüyoruz
    df['has_credit_card'] = df['has_credit_card'].astype(bool)
    df['is_active_member'] = df['is_active_member'].astype(bool)
    df['is_churned'] = df['is_churned'].astype(bool)

    # Yuvarlama YAPMADAN (kesme / truncation yaparak) virgülden sonraki 2 basamağı alıyoruz
    df['balance'] = np.trunc(df['balance'] * 100) / 100
    df['estimated_salary'] = np.trunc(df['estimated_salary'] * 100) / 100

    return df

def insert_data_into_db(df, engine):
    """Kaggle veri setini PostgreSQL 'customers' tablosuna toplu olarak aktarır."""
    print("[*] 10.000 adet müşteri kaydı doğum tarihleriyle PostgreSQL'e yazılıyor...")
    df.to_sql('customers', con=engine, if_exists='append', index=False)
    print(f"[+] Tebrikler! {len(df)} adet müşteri kaydı veritabanına kalıcı olarak aktarıldı.")

if __name__ == "__main__":
    # Veritabanı motorunu (engine) başlatıyoruz
    db_uri = get_connection_string()
    engine = create_engine(db_uri)

    # 1. Tablo şemasını ve indeksleri sıfırdan oluştur
    create_table_and_indexes(engine)

    # 2. Kaggle verisini çek, takvime uygun doğum tarihlerini hesapla
    kaggle_df = load_kaggle_bank_data()

    # 3. PostgreSQL veritabanına kalıcı olarak kaydet
    insert_data_into_db(kaggle_df, engine)

    print("\n[V] Veritabanı kurulumu tamamlandı! Veriler artık kalıcı olarak PostgreSQL içinde saklanıyor.")
