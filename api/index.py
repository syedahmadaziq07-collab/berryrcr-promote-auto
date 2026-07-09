"""
Vercel Python entrypoint for Telegram webhook mode.

Keep this module cheap to import. Health checks must work even when bot
dependencies or environment variables are broken.
"""

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[1]
BOT_DIR = ROOT_DIR / "bot"

for path in (str(ROOT_DIR), str(BOT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

app = FastAPI(title="Promote Auto - Vercel Webhook")

bot = None
dp = None
_scheduler_service = None
_bot_setup_lock = None
bot_setup_error = None
bot_setup_error_type = None


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _env(name):
    return os.getenv(name, "").strip()


def get_bot_setup_lock():
    global _bot_setup_lock

    if _bot_setup_lock is None:
        import asyncio

        _bot_setup_lock = asyncio.Lock()

    return _bot_setup_lock


def load_local_env():
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT_DIR / ".env")
        load_dotenv(BOT_DIR / ".env")
    except Exception as exc:
        logger.warning("[STARTUP] dotenv load failed: %s", exc)


async def ensure_bot_ready():
    """Lazy-load aiogram, handlers, config, scheduler, Telethon/Supabase chain."""
    global bot, dp, _scheduler_service, bot_setup_error, bot_setup_error_type

    if bot is not None and dp is not None:
        return

    async with get_bot_setup_lock():
        if bot is not None and dp is not None:
            return

        try:
            load_local_env()

            from aiogram import Bot, Dispatcher
            from aiogram.fsm.storage.memory import MemoryStorage
            from config import BOT_TOKEN
            from handlers import all_routers
            from services import scheduler_service

            if not BOT_TOKEN:
                raise RuntimeError("BOT_TOKEN is not configured")

            bot_instance = Bot(token=BOT_TOKEN)
            dispatcher = Dispatcher(storage=MemoryStorage())

            for router in all_routers:
                dispatcher.include_router(router)

            scheduler_service.set_bot(bot_instance)

            bot = bot_instance
            dp = dispatcher
            _scheduler_service = scheduler_service
            bot_setup_error = None
            bot_setup_error_type = None
            logger.info("[STARTUP] Bot setup completed for webhook mode")

        except Exception as exc:
            bot = None
            dp = None
            _scheduler_service = None
            bot_setup_error = str(exc)
            bot_setup_error_type = type(exc).__name__
            logger.error("[STARTUP] Bot setup failed: %s", exc, exc_info=True)
            raise HTTPException(
                status_code=500,
                detail=f"Bot setup failed: {bot_setup_error_type}: {bot_setup_error}",
            ) from exc


def _check_cron_secret(request: Request):
    expected = _env("CRON_SECRET")
    if not expected:
        raise HTTPException(status_code=500, detail="CRON_SECRET not configured")

    auth_header = request.headers.get("authorization", "")
    query_secret = request.query_params.get("secret", "")

    if auth_header != f"Bearer {expected}" and query_secret != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


def _check_admin_secret(request: Request):
    expected = _env("ADMIN_WEBHOOK_SETUP_SECRET")
    supplied = request.headers.get("x-admin-secret", "")
    query_secret = request.query_params.get("secret", "")

    if not expected or (supplied != expected and query_secret != expected):
        raise HTTPException(status_code=403, detail="Invalid admin secret")


@app.get("/")
async def root():
    return {
        "status": "ok",
        "app": "Promote Auto by @berryrcr",
        "mode": "vercel-webhook",
        "bot_ready": bot is not None and dp is not None,
        "timestamp": _utc_now(),
    }


@app.get("/api/ping")
async def ping():
    return {"ok": True}


@app.get("/api/health")
async def health():
    return {
        "status": "healthy",
        "bot_ready": bot is not None and dp is not None,
        "bot_setup_error": bot_setup_error,
        "timestamp": _utc_now(),
    }


@app.get("/api/debug/bot-setup")
async def debug_bot_setup(request: Request):
    _check_admin_secret(request)

    try:
        await ensure_bot_ready()
        return {
            "ok": True,
            "bot_ready": bot is not None and dp is not None,
            "error": None,
            "type": None,
        }
    except HTTPException as exc:
        logger.error("[DEBUG] Bot setup debug failed: %s", exc.detail, exc_info=True)
        return {
            "ok": False,
            "bot_ready": False,
            "error": bot_setup_error or str(exc.detail),
            "type": bot_setup_error_type or type(exc).__name__,
        }
    except Exception as exc:
        logger.error("[DEBUG] Bot setup debug failed: %s", exc, exc_info=True)
        return {
            "ok": False,
            "bot_ready": False,
            "error": str(exc),
            "type": type(exc).__name__,
        }


@app.post("/api/admin/set-webhook")
async def set_webhook(request: Request):
    await ensure_bot_ready()

    expected_admin_secret = _env("ADMIN_WEBHOOK_SETUP_SECRET")
    admin_secret = request.headers.get("x-admin-secret", "")
    if not expected_admin_secret or admin_secret != expected_admin_secret:
        raise HTTPException(status_code=403, detail="Invalid admin secret")

    public_url = _env("VERCEL_PUBLIC_URL").rstrip("/")
    if not public_url:
        raise HTTPException(status_code=500, detail="VERCEL_PUBLIC_URL not configured")

    webhook_secret = _env("TELEGRAM_WEBHOOK_SECRET")
    if not webhook_secret:
        raise HTTPException(status_code=500, detail="TELEGRAM_WEBHOOK_SECRET not configured")

    webhook_url = f"{public_url}/api/telegram/webhook"
    await bot.set_webhook(
        url=webhook_url,
        secret_token=webhook_secret,
        drop_pending_updates=True,
    )

    logger.info("[WEBHOOK] Telegram webhook set to %s", webhook_url)
    return {"ok": True, "webhook_url": webhook_url}


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    await ensure_bot_ready()

    expected_secret = _env("TELEGRAM_WEBHOOK_SECRET")
    if not expected_secret:
        raise HTTPException(status_code=500, detail="TELEGRAM_WEBHOOK_SECRET not configured")

    received_secret = request.headers.get("x-telegram-bot-api-secret-token", "")
    if received_secret != expected_secret:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    data = await request.json()

    from aiogram.types import Update

    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return {"ok": True}


@app.get("/api/cron/promote")
async def cron_promote(request: Request):
    _check_cron_secret(request)
    await ensure_bot_ready()

    try:
        from services.supabase_service import get_client

        client = await get_client()
        response = await (
            client.table("promo_settings")
            .select("user_id, delay_minutes, last_promote_at, next_promote_at")
            .eq("is_running", True)
            .execute()
        )

        rows = response.data or []
        now = datetime.now(timezone.utc)
        to_run = []

        for row in rows:
            user_id = int(row["user_id"])
            delay_minutes = row.get("delay_minutes") or 60
            last_promote_at = row.get("last_promote_at")
            next_promote_at = row.get("next_promote_at")

            due_at_raw = next_promote_at or last_promote_at
            if due_at_raw is None:
                to_run.append(user_id)
                continue

            try:
                due_at = _parse_datetime(due_at_raw)
                if next_promote_at is None:
                    from datetime import timedelta

                    due_at = due_at + timedelta(minutes=delay_minutes)
            except Exception as exc:
                logger.warning(
                    "[CRON] Failed to parse promo timestamp for user_id=%s: %s",
                    user_id,
                    exc,
                )
                to_run.append(user_id)
                continue

            if now >= due_at:
                to_run.append(user_id)

        if not to_run:
            return {
                "ok": True,
                "checked": len(rows),
                "triggered": 0,
                "errors": [],
            }

        tasks = [
            _scheduler_service.run_promo_once_for_user(user_id, is_immediate=False)
            for user_id in to_run
        ]
        import asyncio

        results = await asyncio.gather(*tasks, return_exceptions=True)

        errors = [
            {"user_id": user_id, "error": str(result)}
            for user_id, result in zip(to_run, results)
            if isinstance(result, Exception)
        ]

        return {
            "ok": True,
            "checked": len(rows),
            "triggered": len(to_run),
            "errors": errors,
            "user_ids": to_run,
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[CRON] Promote cron failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Cron promote failed") from exc


def _parse_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)
