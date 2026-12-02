from http.server import BaseHTTPRequestHandler
import json
import hmac
import os
import sys
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse


ROOT_DIR = Path(__file__).resolve().parents[1]
BOT_DIR = ROOT_DIR / "bot"

for path in (str(ROOT_DIR), str(BOT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)


bot = None
dp = None
scheduler_service = None
update_model = None
bot_setup_error = None
bot_setup_error_type = None
dispatcher_instance = None
update_cls_global = None
scheduler_module_global = None
dispatcher_setup_error = None


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def env(name):
    return os.getenv(name, "").strip()


def log_exception(prefix, exc):
    try:
        import traceback

        print(f"{prefix}: {type(exc).__name__}: {exc}")
        traceback.print_exc()
    except Exception:
        print(f"{prefix}: {exc}")


class BotSetupError(Exception):
    pass


def load_local_env():
    from dotenv import load_dotenv

    load_dotenv(ROOT_DIR / ".env")
    load_dotenv(BOT_DIR / ".env")


async def build_bot_only():
    global bot_setup_error, bot_setup_error_type

    bot_instance = None
    try:
        import asyncio

        await asyncio.sleep(0)
        load_local_env()

        from aiogram import Bot
        from config import BOT_TOKEN

        if not BOT_TOKEN:
            raise RuntimeError("BOT_TOKEN is not configured")

        bot_instance = Bot(token=BOT_TOKEN)
        bot_setup_error = None
        bot_setup_error_type = None
        return bot_instance

    except Exception as exc:
        if bot_instance is not None:
            await close_bot_runtime(bot_instance)
        bot_setup_error = str(exc)
        bot_setup_error_type = type(exc).__name__
        log_exception("[BOT_SETUP] failed", exc)
        raise BotSetupError(f"{bot_setup_error_type}: {bot_setup_error}") from exc


def get_dispatcher_runtime():
    global dispatcher_instance, update_cls_global, scheduler_module_global
    global dispatcher_setup_error

    if dispatcher_instance is not None:
        return dispatcher_instance, update_cls_global, scheduler_module_global

    try:
        from aiogram import Dispatcher
        from services.production_storage import ProductionStorage
        from aiogram.types import Update
        from handlers import all_routers
        from services import scheduler_service as scheduler_module

        dispatcher = Dispatcher(storage=ProductionStorage())

        for router in all_routers:
            dispatcher.include_router(router)

        dispatcher_instance = dispatcher
        update_cls_global = Update
        scheduler_module_global = scheduler_module
        dispatcher_setup_error = None

        return dispatcher_instance, update_cls_global, scheduler_module_global

    except Exception as exc:
        dispatcher_instance = None
        update_cls_global = None
        scheduler_module_global = None
        dispatcher_setup_error = f"{type(exc).__name__}: {exc}"
        log_exception("[DISPATCHER_SETUP] failed", exc)
        raise


async def close_bot_runtime(bot_instance):
    try:
        await bot_instance.session.close()
    except Exception as exc:
        log_exception("[BOT_SETUP] close session failed", exc)


async def debug_bot_setup_async():
    bot_instance = await build_bot_only()
    try:
        me = await bot_instance.get_me()
        return {
            "ok": True,
            "bot_ready": True,
            "bot_username": me.username,
            "error": None,
            "type": None,
        }
    finally:
        await close_bot_runtime(bot_instance)


async def set_webhook_async():
    bot_instance = await build_bot_only()
    try:
        public_url = env("VERCEL_PUBLIC_URL").rstrip("/")
        if not public_url:
            raise RuntimeError("VERCEL_PUBLIC_URL not configured")

        webhook_secret = env("TELEGRAM_WEBHOOK_SECRET")
        if not webhook_secret:
            raise RuntimeError("TELEGRAM_WEBHOOK_SECRET not configured")

        webhook_url = f"{public_url}/api/telegram/webhook"
        await bot_instance.set_webhook(
            url=webhook_url,
            secret_token=webhook_secret,
            drop_pending_updates=False,
        )
        return webhook_url
    finally:
        await close_bot_runtime(bot_instance)


async def process_telegram_update_async(data):
    bot_instance = await build_bot_only()
    try:
        dispatcher, update_cls, scheduler_module = get_dispatcher_runtime()
        scheduler_module.set_bot(bot_instance)

        from services.supabase_service import request_client_scope

        update = update_cls.model_validate(data, context={"bot": bot_instance})
        async with request_client_scope():
            await dispatcher.feed_update(bot_instance, update)
        return {"ok": True}
    finally:
        await close_bot_runtime(bot_instance)


async def database_health_async():
    load_local_env()
    from services.supabase_service import get_client, request_client_scope

    async with request_client_scope():
        client = await get_client()
        await client.table("bot_users").select("id").limit(1).execute()
        await client.table("bot_fsm_state").select("state").limit(1).execute()


async def cron_promote_async():
    # Legacy account-session worker remains disabled.
    if env("APPROVED_CHANNEL_UI_ENABLED") != "true" or env("APPROVED_CHANNEL_PILOT_ENABLED") != "true":
        return {"ok": True, "promotion_enabled": False, "pilot_enabled": False}
    from config import ADMIN_ID
    from services.supabase_service import get_client, request_client_scope
    from services.approved_channel_worker import tick

    if ADMIN_ID <= 0:
        raise RuntimeError("Pilot owner not configured")
    bot_instance = await build_bot_only()
    try:
        async with request_client_scope():
            client = await get_client()
            result = await tick(bot_instance, client, ADMIN_ID)
        return {"ok": True, "promotion_enabled": False, "pilot_enabled": True, **result}
    finally:
        await close_bot_runtime(bot_instance)


def run_async(coro):
    import asyncio

    return asyncio.run(coro)


class handler(BaseHTTPRequestHandler):
    def send_json(self, status_code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("content-length", "0") or "0")
        if length <= 0:
            return {}
        raw_body = self.rfile.read(length)
        if not raw_body:
            return {}
        return json.loads(raw_body.decode("utf-8"))

    def get_path(self):
        return urlparse(self.path).path.rstrip("/") or "/"

    def get_query(self):
        parsed = parse_qs(urlparse(self.path).query)
        return {key: values[-1] if values else "" for key, values in parsed.items()}

    def check_admin_secret(self, allow_query=False):
        expected = env("ADMIN_WEBHOOK_SETUP_SECRET")
        supplied = self.headers.get("x-admin-secret", "")
        query_secret = self.get_query().get("secret", "") if allow_query else ""
        if not expected or (supplied != expected and query_secret != expected):
            self.send_json(403, {"ok": False, "error": "Invalid admin secret"})
            return False
        return True

    def check_cron_secret(self):
        expected = env("CRON_SECRET")
        if not expected:
            self.send_json(500, {"ok": False, "error": "CRON_SECRET not configured"})
            return False

        auth_header = self.headers.get("authorization", "")
        if not hmac.compare_digest(auth_header.encode(), f"Bearer {expected}".encode()):
            self.send_json(401, {"ok": False, "error": "Unauthorized"})
            return False

        return True

    def do_GET(self):
        path = self.get_path()

        if path in ("/", "/api", "/api/index.py"):
            self.send_json(200, {
                "status": "ok",
                "app": "Promote Auto by @berryrcr",
                "mode": "vercel-webhook",
                "runtime": "base-http-handler",
                "bot_ready": False,
                "timestamp": utc_now(),
            })
            return

        if path == "/api/ping":
            self.send_json(200, {"ok": True})
            return

        if path == "/api/health":
            try:
                run_async(database_health_async())
                self.send_json(200, {
                    "status": "healthy",
                    "database_ready": True,
                    "persistent_fsm": True,
                    "customer_payments_enabled": bool(env("ADMIN_ID") and os.path.isfile(os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "payment", "qr.jpg"))),
                    "wallet_reload_only": True,
                    "paid_plans_enabled": False,
                    "promotion_enabled": False,
                    "timestamp": utc_now(),
                })
            except Exception as exc:
                print(f"[HEALTH] Database check failed: {type(exc).__name__}")
                self.send_json(503, {
                    "status": "degraded",
                    "database_ready": False,
                    "timestamp": utc_now(),
                })
            return

        if path == "/api/debug/bot-setup":
            self.handle_debug_bot_setup()
            return

        if path == "/api/cron/promote":
            self.handle_cron_promote()
            return

        self.send_json(404, {"ok": False, "error": "Not found", "path": path})

    def do_POST(self):
        path = self.get_path()

        if path == "/api/admin/set-webhook":
            self.handle_set_webhook()
            return

        if path == "/api/telegram/webhook":
            self.handle_telegram_webhook()
            return

        self.send_json(404, {"ok": False, "error": "Not found", "path": path})

    def handle_debug_bot_setup(self):
        if not self.check_admin_secret(allow_query=True):
            return

        try:
            self.send_json(200, run_async(debug_bot_setup_async()))
        except Exception as exc:
            log_exception("[DEBUG] bot setup failed", exc)
            self.send_json(200, {
                "ok": False,
                "bot_ready": False,
                "error": bot_setup_error or str(exc),
                "type": bot_setup_error_type or type(exc).__name__,
            })

    def handle_set_webhook(self):
        if not self.check_admin_secret(allow_query=True):
            return

        try:
            webhook_url = run_async(set_webhook_async())
            self.send_json(200, {"ok": True, "webhook_url": webhook_url})

        except Exception as exc:
            log_exception("[WEBHOOK] set webhook failed", exc)
            self.send_json(500, {
                "ok": False,
                "error": str(exc),
                "type": type(exc).__name__,
                "bot_setup_error": bot_setup_error,
                "bot_setup_error_type": bot_setup_error_type,
            })

    def handle_telegram_webhook(self):
        expected_secret = env("TELEGRAM_WEBHOOK_SECRET")
        if not expected_secret:
            self.send_json(500, {
                "ok": False,
                "error": "TELEGRAM_WEBHOOK_SECRET not configured",
            })
            return

        received_secret = self.headers.get("x-telegram-bot-api-secret-token", "")
        if received_secret != expected_secret:
            self.send_json(403, {"ok": False, "error": "Invalid webhook secret"})
            return

        try:
            data = self.read_json_body()
            result = run_async(process_telegram_update_async(data))
            self.send_json(200, result)

        except Exception as exc:
            log_exception("[WEBHOOK] update failed", exc)
            self.send_json(500, {
                "ok": False,
                "error": str(exc),
                "type": type(exc).__name__,
                "bot_setup_error": bot_setup_error,
                "bot_setup_error_type": bot_setup_error_type,
                "dispatcher_setup_error": dispatcher_setup_error,
            })

    def handle_cron_promote(self):
        if not self.check_cron_secret():
            return

        try:
            self.send_json(200, run_async(cron_promote_async()))
        except Exception as exc:
            print(f"[CRON] failed: {type(exc).__name__}")
            self.send_json(500, {"ok": False, "error": "Scheduler tick not confirmed"})
