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

7. num_of_products (Ürün Sayısı) neden 3-4 üründe churn fırlar?
    Neden Böyle Bir Şey Oluyor? (Bankacılık Gerçeği):
    +Ürün Yorgunluğu ve Masraflar: Banka şube hedeflerini tutturmak için müşteriye zorla 3. ve 4. ürünleri
        (ekstra kredi kartı, zorunlu hayat sigortası, KMH/avans hesap) satmıştır. Müşteri ekstrede her ay aidat,
        dosya masrafı ve sigorta kesintisi görünce sinirlenip bankayla tüm ilişkisini kesmektedir!
    +Finansal Borç Sıkışıklığı: Bir kişinin aynı bankada 3-4 farklı kredi/ürün kullanması genelde borcu
        borçla kapatmaya çalıştığını gösterir. Müşteri tıkandığında veya banka limitini kestiğinde hesapları
        kapatıp icralık/kayıp duruma düşmektedir.

8. "Neden veri yükleme işlemini tek bir Transaction (Atomicity - Ya Hep Ya Hiç) içine aldık?"
   customers tablosuna veri yazıldıktan hemen sonra (örneğin elektrik kesintisi veya bellek hatasıyla)
   customer_accounts yazımı patlarsa veritabanı yarım kalır (customers dolu, hesaplar boş).
   İki tablo yazımını tek bir 'with engine.begin() as conn:' transaction bloğuna aldık; böylece
   biri hata verirse PostgreSQL otomatik ROLLBACK yaparak her şeyi geri alır ve veri bütünlüğü (ACID) korunur.

9. "Doğum tarihi ve dinamik yaş hesabında 1 yıllık kayma neden oluşur ve nasıl önledik?"
   Doğum yılı sadece 'bugünün yılı - yaş' formülüyle hesaplanırsa, doğum günü henüz içinde bulunduğumuz
   ay ve günden sonra olan kişilerin yaşı PostgreSQL'in AGE() fonksiyonunda 1 yaş küçük çıkar (Örn: Kasım 2026'da
   Aralık 1996 doğumlu biri henüz doğum gününü kutlamadığı için 30 değil 29 görünür).
   Bu yüzden henüz gelmemiş ay ve günlerde yılı 1 yıl daha geriye çekerek PostgreSQL yaşının Kaggle orijinal
   yaşıyla birebir (%100) örtüşmesini sağladık.

10. "Neden 'tc_no' ve 'customer_id' için manuel indeks oluşturmaktan kaçındık (Redundant Index)?"
    PostgreSQL, şemada PRIMARY KEY ve UNIQUE olarak tanımlanan tüm sütunlar için arka planda zaten otomatik
    olarak birer benzersiz B-Tree indeks oluşturur. Kodda tekrar CREATE INDEX yazmak aynı sütuna ikinci bir
    kopya indeks açar (Redundant). Bu da gereksiz disk harcar ve INSERT/UPDATE işlemlerini yavaşlatır.
    Bu sebeple sadece kısıtlaması olmayan sütunlara (is_churned, is_active_member vb.) manuel indeks tanımladık.
"""
"""
==============================================================================
VERİTABANI KURULUM VE VERİ ZENGİNLEŞTİRME (DATA INGESTION & ENRICHMENT)
==============================================================================
Bu betik:
1. 3NF (Üçüncü Normal Form) standardına uygun ilişkili 5 tablo oluşturur:
   - customers: Müşteri kimlik ve demografik verileri (T.C. Kimlik No, İsim, Doğum Tarihi, Şehir).
   - customer_accounts: Finansal hesap verileri (Kredi skoru, Bakiye, Ürün adedi vb.).
   - churn_predictions: Yapay zeka modelinin üreteceği tahminlerin yazılacağı hedef tablo.
   - users: Sistem kullanıcıları ve rolleri (admin / analyst).
   - refresh_tokens: Oturum yenileme belirteçlerinin SHA-256 özetleri ve iptal durumu.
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
from pathlib import Path
import random
import sys
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config.db_config import get_connection_string
from src.config.security_config import SECURITY_CONFIG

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

    create_users_table = """
    CREATE TABLE IF NOT EXISTS users (
        user_id SERIAL PRIMARY KEY,
        username VARCHAR(50) UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role VARCHAR(20) NOT NULL CHECK (role IN ('admin', 'analyst')),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """

    create_refresh_tokens_table = """
    CREATE TABLE IF NOT EXISTS refresh_tokens (
        token_id SERIAL PRIMARY KEY,
        user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
        token_hash VARCHAR(64) UNIQUE NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL,
        revoked BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    );
    """

    create_indexes_query = """
    CREATE INDEX IF NOT EXISTS idx_accounts_is_churned ON customer_accounts(is_churned);
    CREATE INDEX IF NOT EXISTS idx_accounts_is_active ON customer_accounts(is_active_member);
    CREATE INDEX IF NOT EXISTS idx_predictions_latest ON churn_predictions(customer_id, prediction_date DESC, prediction_id DESC);
    CREATE INDEX IF NOT EXISTS idx_predictions_churn_prob ON churn_predictions(predicted_churn, churn_probability DESC);
    CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user_active ON refresh_tokens(user_id, revoked, expires_at);
    """

    with engine.begin() as connection:
        print("[*] Tablo şemaları kontrol ediliyor (IF NOT EXISTS)...")
        connection.execute(text(create_customers_table))
        connection.execute(text(create_accounts_table))
        connection.execute(text(create_predictions_table))
        connection.execute(text(create_users_table))
        connection.execute(text(create_refresh_tokens_table))

        print("[*] B-Tree performans indeksleri kontrol ediliyor...")
        connection.execute(text(create_indexes_query))

    print("[+] Veritabanı şeması ve ilişkileri güvende ve hazır.")


def seed_default_users(engine):
    """Varsayılan 'admin' ve 'analyst' kullanıcılarını hash'lenmiş şifreyle (yoksa) oluşturur."""
    default_users = [
        {
            "username": "admin",
            "password_hash": generate_password_hash(SECURITY_CONFIG["default_admin_password"]),
            "role": "admin",
        },
        {
            "username": "analyst",
            "password_hash": generate_password_hash(SECURITY_CONFIG["default_analyst_password"]),
            "role": "analyst",
        },
    ]
    insert_user_sql = text("""
        INSERT INTO users (username, password_hash, role)
        VALUES (:username, :password_hash, :role)
        ON CONFLICT (username) DO NOTHING;
    """)
    with engine.begin() as connection:
        for user in default_users:
            connection.execute(insert_user_sql, user)
    print("[+] Varsayılan sistem kullanıcıları ('admin', 'analyst') kontrol edildi.")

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

    # 4. Takvim Kurallarına Uygun ve Yaş Kaymasını Önleyen Doğum Tarihi (date_of_birth) Türetimi
    today = date.today()
    birth_dates = []
    for age in df['Age']:
        birth_month = random.randint(1, 12)
        # Doğum ayı bugünün ayından büyükse (henüz o ay gelmediyse) yılı 1 küçült
        birth_year = today.year - int(age) - (1 if birth_month > today.month else 0)
        max_days = calendar.monthrange(birth_year, birth_month)[1]
        birth_day = random.randint(1, max_days)
        # Aynı ay içindeysek ve gün henüz gelmediyse yine yılı 1 küçült
        if birth_month == today.month and birth_day > today.day:
            birth_year -= 1
        # Yeni yılda 29 Şubat gibi artık gün taşmasını önle
        birth_day = min(birth_day, calendar.monthrange(birth_year, birth_month)[1])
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
    """
    Zenginleştirilmiş veriyi 3NF standartlarında 'customers' ve 'customer_accounts' tablolarına aktarır.
    ACID - Atomicity (Ya Hep Ya Hiç): İki tablo da tek bir transaction içinde yazılır.
    Biri başarısız olursa PostgreSQL otomatik ROLLBACK yaparak veritabanının yarım kalmasını önler.
    """
    print("[*] Veriler tek bir Transaction içinde PostgreSQL'e yazılıyor (Atomicity - ACID)...")
    with engine.begin() as conn:
        print("[*] 1. Aşama: Müşteri kimlik bilgileri 'customers' tablosuna yazılıyor...")
        customers_df = df[['tc_no', 'first_name', 'last_name', 'gender', 'date_of_birth', 'city']].copy()
        customers_df.to_sql('customers', con=conn, if_exists='append', index=False)
        print("[+] 10.000 müşteri kimlik kaydı 'customers' tablosuna aktarıldı.")

        # Veritabanında otomatik oluşan customer_id değerlerini çekiyoruz
        id_mapping = pd.read_sql(text("SELECT customer_id, tc_no FROM customers ORDER BY customer_id;"), con=conn)

        # customer_id'yi hesap tablosuna bağlıyoruz
        accounts_df = pd.merge(df, id_mapping, on='tc_no')
        accounts_df = accounts_df[[
            'customer_id', 'credit_score', 'balance', 'tenure', 'num_of_products',
            'has_credit_card', 'is_active_member', 'estimated_salary', 'is_churned'
        ]]

        print("[*] 2. Aşama: Finansal portföy bilgileri 'customer_accounts' tablosuna yazılıyor...")
        accounts_df.to_sql('customer_accounts', con=conn, if_exists='append', index=False)
        print("[+] 10.000 müşteri hesap kaydı 'customer_accounts' tablosuna başarıyla aktarıldı.")

if __name__ == "__main__":
    db_uri = get_connection_string()
    engine = create_engine(db_uri)

    # 1. 3NF Şema ve İndeksleri Kur (Varsa dokunmaz, sıfırdan kuruyorsa açar)
    create_database_schema(engine)
    seed_default_users(engine)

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
    print("    - 'churn_predictions' tablosu: Yapay zeka tahmin tarihçesi")
    print("    - 'users' & 'refresh_tokens' tabloları: JWT RBAC ve oturum yenileme")
