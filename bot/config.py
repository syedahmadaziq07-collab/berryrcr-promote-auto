import logging
import os
from pathlib import Path

_logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
API_ID: int = int(os.getenv("API_ID", "0"))
API_HASH: str = os.getenv("API_HASH", "")

# ADMIN_ID — wajib untuk server biasa, optional untuk Vercel health check
_admin_id = os.getenv("ADMIN_ID")
if _admin_id:
    ADMIN_ID: int = int(_admin_id)
else:
    # Jangan crash masa import — biar endpoint caller semak keperluan ini
    _logger.warning(
        "[CONFIG] ADMIN_ID tidak dikonfigurasi. "
        "Bot functions memerlukan ADMIN_ID untuk berfungsi penuh."
    )
    ADMIN_ID = 0

SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")

# Vercel serverless: project directory bukan writable — guna /tmp
_is_vercel = os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_URL"))

if _is_vercel:
    SESSIONS_DIR = Path("/tmp") / "sessions"
    MEDIA_DIR = Path("/tmp") / "media"
else:
    SESSIONS_DIR = BASE_DIR / "sessions"
    MEDIA_DIR = BASE_DIR / "media"

for _d in (SESSIONS_DIR, MEDIA_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except Exception as _e:
        _logger.warning("[CONFIG] Gagal buat folder %s: %s", _d, _e)

COIN_PLANS = {
    "PLUS": {
        "name": "PLUS ⭐",
        "coins": 300,
        "price_rm": 3.0,
        "footer_required": True,
        "features": [
            "Auto promote ke kumpulan pilihan",
            "Footer wajib @berryrcr",
            "Sokongan biasa",
        ],
    },
    "PRO": {
        "name": "PRO 🔥",
        "coins": 600,
        "price_rm": 6.0,
        "footer_required": False,
        "features": [
            "Auto promote ke kumpulan pilihan",
            "Boleh tutup footer",
            "Keutamaan sokongan",
        ],
    },
    "PREMIUM": {
        "name": "PREMIUM 💎",
        "coins": 1000,
        "price_rm": 10.0,
        "footer_required": False,
        "features": [
            "Auto promote ke kumpulan pilihan",
            "Boleh tutup footer",
            "Sokongan VIP 24/7",
            "Keutamaan tertinggi",
        ],
    },
}

COIN_TOPUP_PACKAGES = [
    {"coins": 300,  "price_rm": 3.0,  "label": "300 Syiling — RM3"},
    {"coins": 600,  "price_rm": 6.0,  "label": "600 Syiling — RM6"},
    {"coins": 900,  "price_rm": 8.0,  "label": "900 Syiling — RM8"},
    {"coins": 1200, "price_rm": 11.0, "label": "1,200 Syiling — RM11"},
]

# Bayaran pendaftaran userbot (disatukan dalam harga pelan)
USERBOT_PRICE = 0

WEBSITE_URL = "https://t.me/berryrcr"

MIN_DELAY_MINUTES = 5

MANDATORY_FOOTER = "\n\n**🌐 Promote Auto by @berryrcr_bot**"
