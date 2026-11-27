import logging
import sys
from db_config import API_CONFIG

def get_logger(name: str) -> logging.Logger:
    """
    Docker konteynerleri ve canlı ortamlar için standartlaştırılmış loglama nesnesi döndürür.
    print() yerine [Zaman] [Seviye] [Modül] formatında çıktı üretir.
    """
    log_level_str = API_CONFIG.get("log_level", "INFO").upper()
    log_level = getattr(logging, log_level_str, logging.INFO)

    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(log_level)
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            fmt="[%(asctime)s] [%(levelname)s] [%(name)s] - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False

    return logger
