# bot/services/__init__.py
#
# Sengaja dibiarkan kosong.
#
# Import services secara explicit dari setiap file yang memerlukannya:
#   from services.scheduler_service import run_promo_once_for_user
#   from services.supabase_service import get_client
#   from services.telethon_service import fetch_user_groups
#
# Jangan import services secara paksa di sini — ia menyebabkan
# rantaian import berat (telethon, APScheduler) berlaku semasa module load.
