# ==============================================================================
# ÇALIŞMA NOTU
# ==============================================================================

# Soru: Model neye göre düşük, orta veya yüksek seviyede riskli mesajı veriyor?
#
# Cevap: Risk seviyesi kararı `classify_risk_level(probability)` metodunda, modelin
# ürettiği `churn_probability` (0 ile 1 arası terk etme olasılığı) değerine göre verilir:
#
#   1) probability >= self.threshold (~0.6819) -> "Yüksek Risk" (predicted_churn=True)
#      Mesaj: "KRİTİK ALARM: Müşteriyle derhal iletişime geçin. Kredi kartı aidat
#              muafiyeti veya özel mevduat faiz oranı teklif edilmelidir."
#
#   2) 0.35 <= probability < self.threshold   -> "Orta Risk" (predicted_churn=False)
#      Mesaj: "ERKEN UYARI: Müşteri yakından izlenmeli. Mobil bankacılık kullanımını
#              artıracak bonus/puan kampanyası gönderilebilir."
#
#   3) probability < 0.35                     -> "Düşük Risk" (predicted_churn=False)
#      Mesaj: "GÜVENLİ: Müşteri sadakati yüksek görünüyor, ek bir aksiyona gerek yoktur."
#
# İki eşik nereden geliyor?
# - Üst eşik (`self.threshold` = 0.6819): Sabit yazılmadı; eğitim sırasında
#   `scripts/train_model.py` içinde `precision_recall_curve` ile F1 skorunu maksimize
#   eden nokta olarak hesaplanıp `models/optimal_threshold.joblib` dosyasına kaydedildi.
#   Model yeniden eğitilirse bu eşik otomatik olarak güncellenir.
# - Alt eşik (0.35): ML modelinden değil, iş kuralı (business rule) olarak kodda sabit
#   (hardcoded) tanımlıdır. Amacı henüz churn sayılmayan ama tehlikeye yaklaşan
#   müşterileri "Erken Uyarı" bandında ayırmaktır.
#
# Mülakatta sorulabilecek 2 eleştirel nokta:
# - 0.35 neden sabit?: Model eşiği dinamik ama 0.35 sabittir; yeni eğitilen bir modelin
#   eşiği örneğin 0.30 çıkarsa alt eşik üst eşiğin üzerinde kalabilir. İdealde .env/config
#   üzerinden yönetilmeli veya `self.threshold * 0.5` gibi dinamik oranlanmalıdır.
# - Yuvarlama kenar durumu: `predict_for_customer` içinde `predicted_churn` ham
#   `probability` ile, `risk_level` ise 4 haneye yuvarlanmış `rounded_prob` ile
#   karşılaştırılır. Çok nadir de olsa 0.68189 gibi bir sınır değerde
#   `predicted_churn=False` iken `risk_level="Yüksek Risk"` çıkma ihtimali vardır.
# ==============================================================================

"""
==============================================================================
YAPAY ZEKA TAHMİN MOTORU SERVİSİ (services/churn_service.py)
==============================================================================
Eğitilmiş XGBoost Pipeline dosyasını (.joblib) uygulama açılışında SADECE 1 KEZ
RAM'e yükler (Singleton) ve gelen tekil müşteri verileri için milisaniyeler içinde
churn tahmini, risk segmenti ve grafik görselleştirme faktörlerini üretir.
==============================================================================
"""

from pathlib import Path
from typing import Dict, List
import joblib
import pandas as pd
from src.dtos.prediction_dto import (
    PredictSimulationRequestDTO,
    PredictSimulationResponseDTO,
    RiskFactorDTO,
)
from src.exceptions.exceptions import ModelNotLoadedError
from src.ml.features import MODEL_VERSION, apply_feature_engineering
from src.config.logger import get_logger

logger = get_logger(__name__)

MODELS_DIR = Path(__file__).resolve().parent.parent.parent / "models"


class ChurnService:
    """XGBoost modeli ile gerçek zamanlı tahmin ve risk analizi üreten servis."""

    def __init__(self, models_dir: Path = MODELS_DIR):
        self.pipeline = None
        self.threshold = 0.5816  # Model yüklenirse dosyadaki gerçek optimum değer ile ezilir
        self.feature_importances: Dict[str, float] = {}  # XGBoost modelinden dinamik okunacak önem yüzdeleri
        self._load_artifacts(models_dir)

    def _load_artifacts(self, models_dir: Path) -> None:
        """Modeli, optimum eşik değerini ve özellik önem ağırlıklarını uygulama açılışında RAM'e yükler."""
        pipeline_path = models_dir / "churn_xgboost_pipeline.joblib"
        threshold_path = models_dir / "optimal_threshold.joblib"

        if not pipeline_path.exists() or not threshold_path.exists():
            logger.error(f"Model dosyaları bulunamadı: {models_dir}")
            return

        try:
            self.pipeline = joblib.load(pipeline_path)
            self.threshold = float(joblib.load(threshold_path))
            self.feature_importances = self._extract_feature_importances()
            logger.info(
                f"XGBoost Pipeline başarıyla RAM'e yüklendi. "
                f"(Model: {MODEL_VERSION}, Optimum Eşik: {self.threshold:.4f})"
            )
        except Exception as exc:
            logger.error(f"Model yüklenirken beklenmeyen hata: {exc}")
            self.pipeline = None

    def _extract_feature_importances(self) -> Dict[str, float]:
        """
        Yüklenen XGBoost Pipeline'ından özellik önem (Feature Importance) yüzdelerini
        dinamik olarak okur. Model yeniden eğitildiğinde sayılar otomatik güncellenir.
        """
        try:
            classifier = self.pipeline.named_steps["classifier"]
            preprocessor = self.pipeline.named_steps["preprocessor"]
            raw_names = preprocessor.get_feature_names_out()
            importances = classifier.feature_importances_
            return {
                name.replace("num__", "").replace("cat__", "").replace("remainder__", ""): round(float(imp) * 100, 2)
                for name, imp in zip(raw_names, importances)
            }
        except Exception as exc:
            logger.warning(f"Özellik önemleri modelden dinamik okunamadı: {exc}")
            return {}

    def is_ready(self) -> bool:
        """Sağlık kontrolü (/api/health) için modelin bellekte hazır olup olmadığını döner."""
        return self.pipeline is not None

    def classify_risk_level(self, probability: float) -> str:
        """Olasılık değerine göre müşteriyi iş birimlerinin anlayacağı 3 risk segmentine ayırır."""
        if probability >= self.threshold:
            return "Yüksek Risk"
        if probability >= 0.35:
            return "Orta Risk"
        return "Düşük Risk"

    def predict_for_customer(self, customer_features: Dict) -> Dict:
        """
        Tek bir müşteri sözlüğünden (dict) gerçek zamanlı tahmin üretir.
        Hem yeni müşteri kaydında (POST), hem güncellemede (PUT), hem simülasyonda kullanılır.
        """
        if not self.is_ready():
            raise ModelNotLoadedError()

        # 1. Tek satırlık ham DataFrame oluştur
        raw_df = pd.DataFrame([customer_features])

        # 2. Eğitimdeki ile %100 aynı olan features.py boru hattından geçir (Sıfır Train-Serving Skew!)
        X = apply_feature_engineering(raw_df)

        # 3. XGBoost Pipeline ile olasılık tahmini (1 olma ihtimali)
        probability = float(self.pipeline.predict_proba(X)[:, 1][0])
        rounded_prob = round(probability, 4)
        # Karar ve risk segmenti aynı 4 basamaklı olasılık değeri üzerinden tutarlı belirlenir
        predicted_churn = bool(rounded_prob >= self.threshold)

        return {
            "predicted_churn": predicted_churn,
            "churn_probability": rounded_prob,
            "risk_percentage": round(rounded_prob * 100, 2),
            "risk_level": self.classify_risk_level(rounded_prob),
            "model_version": MODEL_VERSION,
        }

    def predict_batch(self, customers_df: pd.DataFrame) -> List[Dict]:
        """
        Birden fazla müşteri kaydını (ör. tüm veritabanı) tek seferde vektörel
        olarak skorlar. Toplu skorlama (POST /api/customers/predict-all) için kullanılır.
        """
        if not self.is_ready():
            raise ModelNotLoadedError()
        if customers_df.empty:
            return []

        # Eğitimdeki ile aynı features.py boru hattından toplu geçir (Sıfır Train-Serving Skew)
        X = apply_feature_engineering(customers_df)
        probs = self.pipeline.predict_proba(X)[:, 1]

        results: List[Dict] = []
        for cid, prob in zip(customers_df["customer_id"].tolist(), probs):
            rounded_prob = round(float(prob), 4)
            results.append({
                "customer_id": int(cid),
                "predicted_churn": bool(rounded_prob >= self.threshold),
                "churn_probability": rounded_prob,
                "model_version": MODEL_VERSION,
            })
        return results

    def simulate_with_chart_data(self, dto: PredictSimulationRequestDTO) -> PredictSimulationResponseDTO:
        """
        POST /api/predict (Canlı Simülasyon):
        Veritabanına dokunmadan tahmin yapar ve Frontend'de grafik çizdirilebilmesi için
        müşterinin öne çıkan risk faktörlerini ve bankacılık aksiyon önerisini döndürür.
        """
        prediction = self.predict_for_customer(dto.model_dump())
        prob = prediction["churn_probability"]
        risk_level = prediction["risk_level"]

        # Bankacıya sunulacak aksiyon önerisi
        if risk_level == "Yüksek Risk":
            recommendation = (
                "KRİTİK ALARM: Müşteriyle derhal iletişime geçin. "
                "Kredi kartı aidat muafiyeti veya özel mevduat faiz oranı teklif edilmelidir."
            )
        elif risk_level == "Orta Risk":
            recommendation = (
                "ERKEN UYARI: Müşteri yakından izlenmeli. "
                "Mobil bankacılık kullanımını artıracak bonus/puan kampanyası gönderilebilir."
            )
        else:
            recommendation = "GÜVENLİ: Müşteri sadakati yüksek görünüyor, ek bir aksiyona gerek yoktur."

        # Frontend grafik gösterimi için modelin en çok dikkat ettiği ana faktörlerin müşteri bazlı özeti
        risk_factors = self._build_risk_factors(dto)

        return PredictSimulationResponseDTO(
            predicted_churn=prediction["predicted_churn"],
            churn_probability=prob,
            risk_percentage=prediction["risk_percentage"],
            threshold_used=round(self.threshold, 4),
            risk_level=risk_level,
            recommendation=recommendation,
            risk_factors=risk_factors,
        )

    def _build_risk_factors(self, dto: PredictSimulationRequestDTO) -> List[RiskFactorDTO]:
        """Simülasyon sonucunu görselleştirmek için modelin gerçek ağırlıklarıyla müşteri etkenlerini analiz eder."""
        imp = self.feature_importances
        balance_impact = round(imp.get("balance", 0.0) + imp.get("is_zero_balance", 0.0), 2)

        return [
            RiskFactorDTO(
                factor="Ürün Sayısı",
                value=f"{dto.num_of_products} Ürün",
                impact_score=imp.get("num_of_products", 0.0),
                status="Risk Artırıcı" if (dto.num_of_products >= 3 or dto.num_of_products == 1) else "Güvenli",
            ),
            RiskFactorDTO(
                factor="Müşteri Yaşı",
                value=f"{dto.age} Yaş",
                impact_score=imp.get("age", 0.0),
                status="Risk Artırıcı" if dto.age >= 45 else "Güvenli",
            ),
            RiskFactorDTO(
                factor="Aktiflik Durumu",
                value="Aktif" if dto.is_active_member else "Pasif (Uyuyan)",
                impact_score=imp.get("is_active_member", 0.0),
                status="Güvenli" if dto.is_active_member else "Risk Artırıcı",
            ),
            RiskFactorDTO(
                factor="Hesap Bakiyesi",
                value=f"{dto.balance:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".") + " TL",
                impact_score=balance_impact,
                status="Risk Artırıcı" if dto.balance == 0 else "Güvenli",
            ),
            RiskFactorDTO(
                factor="Kredi Skoru",
                value=str(dto.credit_score),
                impact_score=imp.get("credit_score", 0.0),
                status="Risk Artırıcı" if dto.credit_score < 500 else "Güvenli",
            ),
        ]
