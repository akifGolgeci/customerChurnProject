import logging                          # Python'ın yerleşik standart loglama kütüphanesi (Docker logları için print yerine kullanılır)
import sys                              # Logları standart çıkış kanalına (stdout/konsol) yönlendirmek için
from src.config.api_config import API_CONFIG        # .env'den gelen LOG_LEVEL ayarını okumak için

def get_logger(name: str) -> logging.Logger:
    """
    Docker konteynerleri ve canlı ortamlar için standartlaştırılmış loglama nesnesi döndürür.
    Her modül kendi adıyla (örn: get_logger(__name__)) çağırır, böylece hatanın hangi dosyadan
    çıktığı loglarda açıkça görünür.
    """
    # .env içindeki 'INFO', 'WARNING', 'ERROR' metnini büyük harfe çevirip alır
    log_level_str = API_CONFIG.get("log_level", "INFO").upper()
    
    # Metin olan seviyeyi Python logging kütüphanesinin sayısal sabitlerine (örn: logging.INFO) dönüştürür
    log_level = getattr(logging, log_level_str, logging.INFO)

    # İstenen modül adına göre bir Logger nesnesi oluşturur veya mevcut olanı getirir
    logger = logging.getLogger(name)
    
    # Eğer bu logger'a daha önce bir handler (çıktı kanalı) eklenmemişse ekle.
    # (Bu kontrol yapılmazsa fonksiyon her çağrıldığında aynı log ekrana 2-3 kez basılır!)
    if not logger.handlers:
        logger.setLevel(log_level)
        
        # StreamHandler(sys.stdout): Logların Docker'ın yakalayabildiği standart konsol akışına basılmasını sağlar
        handler = logging.StreamHandler(sys.stdout)
        
        # Logun ekrandaki görünüm şablonu: [Tarih Saat] [Seviye] [Dosya Adı] - Mesaj
        formatter = logging.Formatter(
            fmt="[%(asctime)s] [%(levelname)s] [%(name)s] - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        
        # Biçimlendiriciyi çıkış kanalına bağla ve kanalı logger'a ekle
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        
        # Logların üst (root) logger'a sıçrayıp çift yazılmasını engeller
        logger.propagate = False

    return logger
