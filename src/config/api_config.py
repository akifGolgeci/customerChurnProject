import os
from dotenv import load_dotenv

load_dotenv()

# Flask REST API Ayarları
API_CONFIG = {
    "host": os.getenv("API_HOST", "0.0.0.0"),           # 0.0.0.0: Docker içinde dış dünyadan/tarayıcıdan gelen istekleri kabul eder
    "port": int(os.getenv("API_PORT", "5000")),           # Flask sunucusunun dinleyeceği port
    "log_level": os.getenv("LOG_LEVEL", "INFO")         # Log detay seviyesi (INFO, WARNING, ERROR)
}
