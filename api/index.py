"""
Vercel Python entrypoint — api/index.py

Architecture:
  - Telegram updates diterima melalui POST /api/telegram/webhook (webhook mode)
  - Promote berkala dikendalikan oleh GET /api/cron/promote (UptimeRobot/cron, setiap 5 minit)
  - bot/main.py masih boleh run secara berasingan untuk server biasa / Northflank

PENTING:
  - Tiada polling / getUpdates di sini
  - Tiada APScheduler global yang bergantung kepada process hidup 24/7
  - Tiada infinite loop
  - Bot setup LAZY — hanya berlaku semasa request pertama yang memerlukannya
  - /api/health sentiasa return 200 tanpa bergantung kepada bot setup
"""

# ── Standard library + FastAPI sahaja di peringkat module ─────────────────
import sys
import os
import asyncio
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request, HTTPException

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Path setup — supaya import dari bot/ berfungsi ────────────────────────
ROOT_DIR = Path(__file__).resolve().parents[1]
BOT_DIR = ROOT_DIR / "bot"
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(BOT_DIR))

# ── Load .env jika ada (development local) ────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv(BOT_DIR / ".env")
    load_dotenv(ROOT_DIR / ".env")
except Exception as _e:
    logger.warning("[STARTUP] dotenv load gagal: %s", _e)

# ── Env secrets — baca awal supaya health endpoint boleh reply ────────────
TELEGRAM_WEBHOOK_SECRET: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
ADMIN_WEBHOOK_SETUP_SECRET: str = os.getenv("ADMIN_WEBHOOK_SETUP_SECRET", "")
CRON_SECRET: str = os.getenv("CRON_SECRET", "")
VERCEL_PUBLIC_URL: str = os.getenv("VERCEL_PUBLIC_URL", "").rstrip("/")

# ── Lazy bot state — TIDAK diinisialisasi semasa module load ──────────────
bot = None
dp = None
_scheduler_service = None
bot_setup_error: str | None = None
_bot_setup_done: bool = False


def ensure_bot_ready():
    """
    Inisialisasi bot, dispatcher, dan scheduler service sekali sahaja.
    Dipanggil oleh endpoint yang memerlukan bot — BUKAN oleh /api/health.

    Thread-safe untuk single-threaded async Vercel environment.
    Jika setup gagal, raise HTTPException 500 dengan mesej ralat.
    """
    global bot, dp, _scheduler_service, bot_setup_error, _bot_setup_done

    # Sudah siap — return terus
    if _bot_setup_done and bot is not None:
        return

    # Setup pernah gagal — jangan cuba lagi, raise terus
    if _bot_setup_done and bot is None:
        raise HTTPException(
            status_code=500,
            detail=f"Bot setup gagal: {bot_setup_error or 'unknown error'}",
        )

    try:
        # ── Import berat hanya berlaku di sini, bukan semasa module load ──
        from config import BOT_TOKEN                               # noqa: PLC0415
        from handlers import all_routers                           # noqa: PLC0415
        from services import scheduler_service as _svc             # noqa: PLC0415
        from aiogram import Bot, Dispatcher                        # noqa: PLC0415
        from aiogram.fsm.storage.memory import MemoryStorage       # noqa: PLC0415

        if not BOT_TOKEN:
            raise RuntimeError("BOT_TOKEN tidak dikonfigurasi dalam environment variables")

        bot = Bot(token=BOT_TOKEN)
        dp = Dispatcher(storage=MemoryStorage())

        for router in all_routers:
            dp.include_router(router)

        _scheduler_service = _svc
        _scheduler_service.set_bot(bot)

        _bot_setup_done = True
        logger.info("[STARTUP] Bot setup berjaya — aiogram + handlers loaded")

    except Exception as err:
        bot_setup_error = str(err)
        _bot_setup_done = True   # Jangan cuba semula — simpan error state
        bot = None
        dp = None
        _scheduler_service = None
        logger.error("[STARTUP] Bot setup GAGAL: %s", err, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Bot setup gagal: {bot_setup_error}",
        )


# ── FastAPI app ───────────────────────────────────────────────────────────
app = FastAPI(title="Promote Auto — Vercel Webhook")


# ─────────────────────────────────────────────────────────────────────────
# GET /  — Status deployment
# ─────────────────────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {
        "status": "ok",
        "app": "Promote Auto by @berryrcr",
        "mode": "vercel-webhook",
        "bot_ready": bot is not None and dp is not None,
    }


# ─────────────────────────────────────────────────────────────────────────
# GET /api/health  — Health check (SENTIASA 200, tidak pernah crash)
# ─────────────────────────────────────────────────────────────────────────
@app.get("/api/health")
async def health():
    """
    Endpoint ini TIDAK memanggil ensure_bot_ready().
    Ia hanya report status semasa — selamat walaupun semua import gagal.
    """
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "bot_ready": bot is not None and dp is not None,
        "bot_setup_error": bot_setup_error,
    }


# ─────────────────────────────────────────────────────────────────────────
# POST /api/telegram/webhook  — Terima Telegram update
# ─────────────────────────────────────────────────────────────────────────
@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    # Bot mesti ready sebelum proses update
    ensure_bot_ready()

    # Fail-closed: secret mesti dikonfigurasi
    if not TELEGRAM_WEBHOOK_SECRET:
        logger.error("[WEBHOOK] TELEGRAM_WEBHOOK_SECRET tidak dikonfigurasi")
        raise HTTPException(status_code=500, detail="Webhook secret not configured")

    secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if secret != TELEGRAM_WEBHOOK_SECRET:
        logger.warning("[WEBHOOK] Invalid secret token diterima")
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    data = await request.json()

    from aiogram.types import Update as _Update  # noqa: PLC0415
    update = _Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────
# POST /api/admin/set-webhook  — Set Telegram webhook URL
# ─────────────────────────────────────────────────────────────────────────
@app.post("/api/admin/set-webhook")
async def set_webhook(request: Request):
    ensure_bot_ready()

    admin_secret = request.headers.get("x-admin-secret", "")
    if not ADMIN_WEBHOOK_SETUP_SECRET or admin_secret != ADMIN_WEBHOOK_SETUP_SECRET:
        raise HTTPException(status_code=403, detail="Invalid admin secret")

    if not VERCEL_PUBLIC_URL:
        raise HTTPException(status_code=500, detail="VERCEL_PUBLIC_URL not configured")

    webhook_url = f"{VERCEL_PUBLIC_URL}/api/telegram/webhook"

    try:
        await bot.set_webhook(
            url=webhook_url,
            secret_token=TELEGRAM_WEBHOOK_SECRET or None,
            drop_pending_updates=True,
        )
        logger.info("[WEBHOOK] Webhook berjaya ditetapkan: %s", webhook_url)
        return {"ok": True, "webhook_url": webhook_url}
    except Exception as e:
        logger.error("[WEBHOOK] Gagal set webhook: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# ─────────────────────────────────────────────────────────────────────────
# GET /api/cron/promote  — Jalankan promote untuk semua user (UptimeRobot/cron)
# ─────────────────────────────────────────────────────────────────────────
@app.get("/api/cron/promote")
async def cron_promote(request: Request):
    # Bot mesti ready untuk cron juga
    ensure_bot_ready()

    # Fail-closed: CRON_SECRET mesti dikonfigurasi
    expected = CRON_SECRET.strip()
    if not expected:
        logger.error("[CRON] CRON_SECRET tidak dikonfigurasi")
        raise HTTPException(status_code=500, detail="CRON_SECRET not configured")

    # Auth — sokong dua cara:
    #   Cara A: Authorization: Bearer <CRON_SECRET>  (header)
    #   Cara B: ?secret=<CRON_SECRET>                (UptimeRobot monitor URL)
    auth_header = request.headers.get("authorization", "")
    query_secret = request.query_params.get("secret", "")

    valid_header = auth_header == f"Bearer {expected}"
    valid_query = query_secret == expected

    if not (valid_header or valid_query):
        raise HTTPException(status_code=401, detail="Unauthorized")

    logger.info("[CRON] /api/cron/promote dimulakan")

    try:
        from services.supabase_service import get_client  # noqa: PLC0415
        client = await get_client()

        # Ambil semua promo yang is_running=True
        resp = await client.table("promo_settings").select(
            "user_id, delay_minutes, last_promote_at, next_promote_at"
        ).eq("is_running", True).execute()

        rows = resp.data or []
        logger.info("[CRON] Jumpa %d promo aktif", len(rows))

        if not rows:
            return {"ok": True, "triggered": 0, "message": "Tiada promo aktif"}

        now = datetime.now(timezone.utc)
        to_run: list[int] = []

        for row in rows:
            uid = row["user_id"]
            delay_minutes = row.get("delay_minutes") or 60
            last_promote_at = row.get("last_promote_at")

            if last_promote_at is None:
                to_run.append(uid)
                logger.info("[CRON] uid=%s: last_promote_at=None → trigger", uid)
                continue

            try:
                if isinstance(last_promote_at, str):
                    last_dt = datetime.fromisoformat(last_promote_at.replace("Z", "+00:00"))
                else:
                    last_dt = last_promote_at
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)

                next_due = last_dt + timedelta(minutes=delay_minutes)
                if now >= next_due:
                    to_run.append(uid)
                    logger.info("[CRON] uid=%s: next_due=%s ≤ now → trigger", uid, next_due.isoformat())
                else:
                    logger.info("[CRON] uid=%s: next_due=%s > now → skip", uid, next_due.isoformat())
            except Exception as e:
                logger.warning("[CRON] uid=%s: gagal parse last_promote_at: %s — trigger anyway", uid, e)
                to_run.append(uid)

        if not to_run:
            return {"ok": True, "triggered": 0, "message": "Semua promo belum sampai masa"}

        logger.info("[CRON] Akan trigger %d promo: %s", len(to_run), to_run)

        tasks = [
            _scheduler_service.run_promo_once_for_user(uid, is_immediate=False)
            for uid in to_run
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        errors = []
        for uid, result in zip(to_run, results):
            if isinstance(result, Exception):
                logger.error("[CRON] uid=%s: ralat semasa run: %s", uid, result)
                errors.append(str(uid))

        return {
            "ok": True,
            "triggered": len(to_run),
            "errors": errors,
            "user_ids": to_run,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("[CRON] Ralat tidak dijangka: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
