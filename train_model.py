"""
MÜŞTERİ TERK (CHURN) TAHMİN MODELİ EĞİTİM DOSYASI
===================================================
Bu script şu adımları yürütür:
1. PostgreSQL veritabanından müşteri ve hesap verilerini çeker.
2. Özellik mühendisliği (Feature Engineering) ile modele yardımcı yeni değişkenler türetir.
3. Gereksiz sütunları (ID, hedef değişken vb.) temizler.
4. Pipeline & ColumnTransformer kullanarak sayısal verileri ölçekler, kategorikleri kodlar.
5. Sınıf dengesizliğini gidermek için pozitif sınıfa ağırlık (scale_pos_weight) verir.
6. RandomizedSearchCV ile en iyi hiperparametre kombinasyonunu bulur.
7. Precision-Recall eğrisi üzerinden F1 skorunu maksimize eden en optimum karar eşiğini (threshold) hesaplar.
8. Model performans metriklerini ve özellik önem düzeylerini raporlar.
9. Eğitilen en iyi modeli ve eşik değerini diske kaydeder, tahminleri veritabanına yazar.
"""

import os
from pathlib import Path
import joblib                                     # Eğitilmiş modeli ve değişkenleri diske kaydetmek/yüklemek için
import numpy as np                                # Matematiksel ve matris işlemleri için
import pandas as pd                               # Tablosal veri analizi ve manipülasyonu için
from sqlalchemy import create_engine, text        # PostgreSQL veritabanı bağlantısı ve SQL sorguları için
from sklearn.model_selection import (
    train_test_split,                             # Veriyi eğitim ve test olarak bölmek için
    RandomizedSearchCV                            # Hiperparametreleri rastgele kombinasyonlarla aramak için
)
from sklearn.compose import ColumnTransformer     # Farklı sütun tiplerine farklı ön işlemler uygulamak için
from sklearn.pipeline import Pipeline             # Ön işleme ve modeli tek bir zincirde toplamak için
from sklearn.preprocessing import (
    StandardScaler,                               # Sayısal verileri standartlaştırmak (ortalama=0, varyans=1) için
    OneHotEncoder                                 # Kategorik metinleri (örn. Cinsiyet, Şehir) 0 ve 1'lere dönüştürmek için
)
from sklearn.metrics import (
    accuracy_score,                               # Doğruluk oranı (Genel başarı)
    precision_score,                              # Kesinlik (Pozitif dediklerimizin kaçı gerçekten pozitif?)
    recall_score,                                 # Duyarlılık (Gerçek pozitiflerin kaçını yakalayabildik?)
    f1_score,                                     # Precision ve Recall'un harmonik ortalaması
    roc_auc_score,                                # Modelin sınıfları ayırt etme gücü (ROC eğrisi altındaki alan)
    confusion_matrix,                             # Hata / Karmaşıklık matrisi (TP, TN, FP, FN)
    precision_recall_curve                        # Farklı olasılık eşiklerine göre Precision ve Recall değerleri eğrisi
)
from xgboost import XGBClassifier                 # Güçlü, ağaç tabanlı Gradient Boosting algoritması
from db_config import get_connection_string       # Veritabanı bağlantı adresini getiren harici fonksiyon

# Model versiyonu ve kaydedileceği klasör yolu
MODEL_VERSION = "XGBoost_Advanced_F1_Maximized_v4.0"
MODELS_DIR = Path(__file__).resolve().parent / "models"


def fetch_data_from_database(engine):
    """
    PostgreSQL veritabanından 'customers' ve 'customer_accounts' tablolarını
    SQL JOIN kullanarak çeker ve bir Pandas DataFrame olarak döndürür.
    """
    print("[*] 1. Akış Başlatıldı: PostgreSQL'den veriler SQL JOIN ile çekiliyor...")
    
    # Doğum tarihinden yaş hesaplama (AGE) ve müşteri ile hesap tablolarını birleştirme sorgusu
    query = """
    SELECT 
        c.customer_id, c.gender, c.city,
        EXTRACT(YEAR FROM AGE(CURRENT_DATE, c.date_of_birth))::INT AS age,
        a.credit_score, a.balance, a.tenure, a.num_of_products,
        a.has_credit_card, a.is_active_member, a.estimated_salary, a.is_churned
    FROM customers c
    JOIN customer_accounts a ON c.customer_id = a.customer_id
    ORDER BY c.customer_id;
    """
    # Veritabanına güvenli bağlantı açıp SQL sorgusunu çalıştırıyoruz
    with engine.connect() as conn:
        df = pd.read_sql(text(query), con=conn)
    return df


def prepare_features(df):
    """
    Özellik Mühendisliği (Feature Engineering) yapar ve modeli yanıltabilecek
    ya da ezbere yol açabilecek sütunları veri setinden ayıklar.
    """
    print("[*] Veri Ön İşleme ve İleri Seviye Özellik Mühendisliği (Feature Engineering) yapılıyor...")
    
    # Müşteri numaralarını daha sonra veritabanına yazarken eşleştirmek için saklıyoruz
    customer_ids = df['customer_id'].copy()
    
    # Modelin tahmin etmeye çalışacağı HEDEF DEĞİŞKEN (Target): 1 = Terk etti, 0 = Kaldı
    y = df['is_churned'].astype(int)

    # --- 1. YENİ ÖZELLİKLER TÜRETME (İş Mantığı ve Ayırt Edicilik) ---
    # Bakiye / Maaş Oranı: Maaşına oranla hesabında ne kadar para tuttuğunu ölçer
    # 1e-6 (0.000001): Maaş 0 ise sıfıra bölünme hatasını (ZeroDivisionError) engeller
    df['balance_salary_ratio'] = df['balance'] / (df['estimated_salary'] + 1e-6)
    
    # Yaş x Ürün Sayısı Riski: Yaşlı müşterilere çok ürün satılmışsa memnuniyetsizlik riski artabilir
    df['age_product_risk'] = df['age'] * df['num_of_products']
    
    # Düşük Kredi Skoru Bayrağı: Kredi skoru 400'den küçükse 1, değilse 0
    df['is_low_credit'] = (df['credit_score'] < 400).astype(int)
    
    # Sıfır Bakiye Bayrağı: Hesabında hiç para kalmamış olanlar (1) veya olanlar (0)
    df['is_zero_balance'] = (df['balance'] == 0).astype(int)

    # --- 2. GEREKSİZ / ZARARLI SÜTUNLARI ATMA ---
    # customer_id: Model ezberlemesin diye atılır (her müşteriye özel anlamsız numara)
    # is_churned: Zaten tahmin etmeye çalıştığımız hedef sütun (model kopya çekmesin)
    # has_credit_card: İstatistiki olarak terk üzerinde etkisi olmadığı için modelde gürültü yapmasın
    feature_df = df.drop(columns=['customer_id', 'is_churned', 'has_credit_card'])

    return feature_df, y, customer_ids


def build_and_train_pipeline(X, y):
    """
    Ön işleme adımlarını ve XGBoost sınıflandırıcısını bir Pipeline içinde toplar,
    hiperparametre optimizasyonu yapar ve F1 skorunu maksimize eden eşik değerini bulur.
    """
    print("\n" + "=" * 60)
    print("[*] XGBOOST & RANDOMIZED SEARCH CV EĞİTİMİ BAŞLATILIYOR")
    print("=" * 60)

    # Veriyi %80 Eğitim, %20 Test olarak ayırıyoruz.
    # stratify=y: Eğitim ve test parçalarında 'terk eden / etmeyen' oranının birebir aynı kalmasını sağlar.
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )

    # --- 1. SÜTUNLARI TİPLERİNE GÖRE GRUPLAMA ---
    num_cols = ['age', 'credit_score', 'balance', 'tenure', 'num_of_products', 'estimated_salary',
                'balance_salary_ratio', 'age_product_risk']
    cat_cols = ['city', 'gender']
    pass_cols = ['is_active_member', 'is_low_credit', 'is_zero_balance']

    # --- 2. SÜTUN DÖNÜŞTÜRÜCÜ (ColumnTransformer) ---
    preprocessor = ColumnTransformer(
        transformers=[
            # Sayısal sütunların ortalamasını 0, standart sapmasını 1 yaparak aynı ölçeğe çeker
            ('num', StandardScaler(), num_cols),
            # Metin verilerini (örn. Kadın/Erkek, Şehirler) kukla (dummy) 0/1 sütunlarına çevirir
            # drop='first': Çoklu doğrusal bağlantıyı (multicollinearity) önlemek için ilk kategoriyi atar
            # handle_unknown='ignore': Test verisinde daha önce görülmemiş bir kategori çıkarsa hata vermez
            ('cat', OneHotEncoder(drop='first', handle_unknown='ignore'), cat_cols)
        ],
        # pass_cols gibi zaten 0 ve 1 olan ikili sütunlara dokunmadan olduğu gibi geçir (passthrough)
        remainder='passthrough'
    )

    # --- 3. SINIF DENGESİZLİĞİNİ GİDERME (Class Imbalance) ---
    # Terk etmeyenlerin sayısı terk edenlerin sayısından çok daha fazla olduğu için
    # Terk eden (1) sınıfının ağırlığını artırıyoruz: pos_weight = (Kalan Sayısı) / (Giden Sayısı)
    pos_weight = (len(y_train) - sum(y_train)) / sum(y_train)

    # --- 4. TÜM ADIMLARI BİRLEŞTİREN PIPELINE ---
    pipeline = Pipeline(steps=[
        ('preprocessor', preprocessor),                          # 1. Adım: Veriyi temizle ve dönüştür
        ('classifier', XGBClassifier(                            # 2. Adım: Modeli kur
            scale_pos_weight=pos_weight,                         # Azınlık sınıfına (1) daha fazla ceza puanı ver
            eval_metric='logloss',                               # Modelin hata hesaplama yöntemi (Logaritmik Kayıp)
            random_state=42,                                     # Tekrar üretilebilirlik
            n_jobs=-1                                            # Tüm CPU çekirdeklerini kullan
        ))
    ])

    # --- 5. HİPERPARAMETRE ARAMA HAVUZU (Grid) ---
    param_grid = {
        'classifier__n_estimators': [100, 200, 300],              # Oluşturulacak karar ağacı sayısı
        'classifier__max_depth': [3, 5, 7],                       # Bir ağacın inebileceği maksimum derinlik
        'classifier__learning_rate': [0.01, 0.05, 0.1],           # Her ağacın bütüne katkı oranı (öğrenme adımı)
        'classifier__subsample': [0.8, 1.0],                      # Her ağacı eğitirken verinin rastgele kaçta kaçı kullanılsın
        'classifier__colsample_bytree': [0.8, 1.0],               # Her ağaç için sütunların yüzde kaçı seçilsin
        'classifier__gamma': [0, 1, 5],                           # Dal açmak için gereken minimum kayıp azaltımı (budama)
        'classifier__min_child_weight': [1, 3, 5]                 # Yaprak düğümde bulunması gereken minimum ağırlık toplamı
    }

    print("[*] Hiperparametreler taranıyor... (1-2 dakika sürebilir)")
    
    # Belirlenen havuzdan rastgele 15 kombinasyon seçip 3 katlı çapraz doğrulama ile test eder
    search = RandomizedSearchCV(
        estimator=pipeline,
        param_distributions=param_grid,
        n_iter=15,                                               # Denenecek rastgele kombinasyon sayısı
        scoring='f1',                                            # En iyi modeli seçerken odaklanılacak metrik
        cv=3,                                                    # 3 katlı çapraz doğrulama (Cross Validation)
        random_state=42,
        n_jobs=-1
    )
    search.fit(X_train, y_train)                                 # Arama ve eğitim sürecini başlatır

    # En iyi performansı veren parametrelerle baştan eğitilmiş nihai modeli alır
    best_pipeline = search.best_estimator_
    print(f"[+] En İyi Parametreler: {search.best_params_}")

    # --- 6. TEST VE DİNAMİK KARAR EŞİĞİ (Threshold Tuning) ---
    # Modelden doğrudan 0 veya 1 değil, 1 olma olasılıklarını (0.00 ile 1.00 arasında) alıyoruz
    y_proba = best_pipeline.predict_proba(X_test)[:, 1]

    # Farklı karar eşiklerine karşılık gelen Kesinlik (Precision) ve Duyarlılık (Recall) değerlerini çıkarıyoruz
    precisions, recalls, thresholds = precision_recall_curve(y_test, y_proba)
    
    # Her eşik değeri için F1-Skoru formülü: (2 * Precision * Recall) / (Precision + Recall)
    # 1e-8: Sıfıra bölünme riskini engeller
    fscores = (2 * precisions * recalls) / (precisions + recalls + 1e-8)
    
    # En yüksek F1 skorunun bulunduğu indeksi ve o indeksteki optimum eşik değerini buluyoruz
    best_idx = np.argmax(fscores)
    optimal_threshold = thresholds[best_idx]

    print(f"[*] İş Zekası Uygulandı: F1-Skorunu zirveye çıkaran optimum eşik {optimal_threshold:.4f} olarak hesaplandı.")

    # Standart 0.50 eşiği yerine, modelimiz için en ideal olan 'optimal_threshold' değerini kullanarak karar veriyoruz
    y_pred = (y_proba >= optimal_threshold).astype(int)

    # --- 7. MODEL PERFORMANS RAPORU ---
    print("\n" + "-" * 40)
    print("📊 GÜNCELLENMİŞ MODEL BAŞARI METRİKLERİ")
    print("-" * 40)
    print(f"Accuracy  : %{accuracy_score(y_test, y_pred) * 100:.2f}")       # Genel doğru tahmin yüzdesi
    print(f"Precision : %{precision_score(y_test, y_pred) * 100:.2f}")      # 'Gidecek' dediklerimizin kaçı gerçekten gitti
    print(f"Recall    : %{recall_score(y_test, y_pred) * 100:.2f}")         # Gerçekten gidenlerin yüzde kaçını yakaladık
    print(f"F1-Score  : %{f1_score(y_test, y_pred) * 100:.2f}")             # Precision ve Recall'un dengeli skoru
    print(f"ROC-AUC   : %{roc_auc_score(y_test, y_proba) * 100:.2f}")       # Modelin sınıfları genel ayırt etme başarısı

    # Karmaşıklık Matrisi (Hangi sınıfta kaç doğru/yanlış yapıldı)
    cm = confusion_matrix(y_test, y_pred)
    print("\n📋 Karmaşıklık Matrisi:")
    print(f"  Doğru Kalanlar (TN): {cm[0][0]} | Yanlış Alarm (FP): {cm[0][1]}")
    print(f"  Kaçırılanlar   (FN): {cm[1][0]}  | Yakalananlar (TP): {cm[1][1]}")

    # --- 8. ÖZELLİK ÖNEM SIRALAMASI (Hangi Değişken Kararda Ne Kadar Etkili?) ---
    print("\n⭐ ÖZELLİK ÖNEM SIRALAMASI (Feature Importance):")
    xgb_model = best_pipeline.named_steps['classifier']
    preprocessor = best_pipeline.named_steps['preprocessor']

    # OneHotEncoder ile üretilen yeni kategorik sütun isimlerini alıyoruz (örn: city_Germany, gender_Male)
    cat_features = preprocessor.named_transformers_['cat'].get_feature_names_out(['city', 'gender']).tolist()
    all_features = num_cols + cat_features + pass_cols

    # Modelin her özelliğe verdiği önem katsayılarını büyükten küçüğe sıralıyoruz
    importances = xgb_model.feature_importances_
    sorted_idx = np.argsort(importances)[::-1]

    for i, idx in enumerate(sorted_idx, 1):
        if idx < len(all_features):
            print(f"{i}. {all_features[idx]:<25}: %{importances[idx] * 100:.2f}")

    return best_pipeline, optimal_threshold


def write_predictions_to_database(engine, pipeline, threshold, X, customer_ids):
    """
    Modelin ürettiği olasılık ve churn tahminlerini PostgreSQL'deki
    'churn_predictions' tablosuna kaydeder.
    """
    print("\n[*] Tahminler PostgreSQL'e yazılıyor...")

    # Tüm veri kümesi için 1 olma (terk etme) olasılıklarını alıyoruz
    probabilities = pipeline.predict_proba(X)[:, 1]
    # Olasılık optimum eşik değerinden büyük veya eşitse True (Terk Eder), küçükse False
    predictions = (probabilities >= threshold).astype(bool)

    # Veritabanı tablosuna uyumlu bir DataFrame oluşturuyoruz
    predictions_df = pd.DataFrame({
        'customer_id': customer_ids,
        'predicted_churn': predictions,
        'churn_probability': np.round(probabilities, 4),
        'model_version': MODEL_VERSION
    })

    # Eski tahminleri tablodan temizleyip otomatik artan sayaçları sıfırlıyoruz
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE churn_predictions RESTART IDENTITY;"))

    # Yeni tahminleri tabloya ekliyoruz (append)
    predictions_df.to_sql('churn_predictions', con=engine, if_exists='append', index=False)
    print(f"[+] {len(predictions_df)} adet müşteri tahmini PostgreSQL'e başarıyla aktarıldı.")


if __name__ == "__main__":
    # 1. Veritabanı bağlantı adresini al ve bağlantı motorunu oluştur
    db_uri = get_connection_string()
    engine = create_engine(db_uri)

    # 2. Veritabanından ham verileri çek
    raw_df = fetch_data_from_database(engine)
    
    # 3. Özellik mühendisliği ve veri hazırlığını yap
    X, y, customer_ids = prepare_features(raw_df)

    # 4. Pipeline'ı kur, en iyi modeli eğit ve optimum karar eşiğini bul
    best_pipeline, optimal_threshold = build_and_train_pipeline(X, y)

    # 5. Eğitilen modeli ve optimum eşik değerini daha sonra uygulamalarda kullanmak üzere diske kaydet
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(best_pipeline, MODELS_DIR / "churn_xgboost_pipeline.joblib")
    joblib.dump(optimal_threshold, MODELS_DIR / "optimal_threshold.joblib")

    # 6. Tahmin sonuçlarını PostgreSQL veritabanına geri yaz
    write_predictions_to_database(engine, best_pipeline, optimal_threshold, X, customer_ids)
