from http.server import BaseHTTPRequestHandler
import json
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


async def ensure_bot_ready():
    global bot, dp, scheduler_service, update_model
    global bot_setup_error, bot_setup_error_type

    if bot is not None and dp is not None and update_model is not None:
        return

    try:
        import asyncio
        from dotenv import load_dotenv

        await asyncio.sleep(0)
        load_dotenv(ROOT_DIR / ".env")
        load_dotenv(BOT_DIR / ".env")

        from aiogram import Bot, Dispatcher
        from aiogram.fsm.storage.memory import MemoryStorage
        from aiogram.types import Update
        from config import BOT_TOKEN
        from handlers import all_routers
        from services import scheduler_service as scheduler_module

        if not BOT_TOKEN:
            raise RuntimeError("BOT_TOKEN is not configured")

        bot_instance = Bot(token=BOT_TOKEN)
        dispatcher = Dispatcher(storage=MemoryStorage())

        for router in all_routers:
            dispatcher.include_router(router)

        scheduler_module.set_bot(bot_instance)

        bot = bot_instance
        dp = dispatcher
        scheduler_service = scheduler_module
        update_model = Update
        bot_setup_error = None
        bot_setup_error_type = None

    except Exception as exc:
        bot = None
        dp = None
        scheduler_service = None
        update_model = None
        bot_setup_error = str(exc)
        bot_setup_error_type = type(exc).__name__
        log_exception("[BOT_SETUP] failed", exc)
        raise BotSetupError(f"{bot_setup_error_type}: {bot_setup_error}") from exc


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
        query_secret = self.get_query().get("secret", "")
        if auth_header != f"Bearer {expected}" and query_secret != expected:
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
                "bot_ready": bot is not None and dp is not None,
                "timestamp": utc_now(),
            })
            return

        if path == "/api/ping":
            self.send_json(200, {"ok": True})
            return

        if path == "/api/health":
            self.send_json(200, {
                "status": "healthy",
                "bot_ready": bot is not None and dp is not None,
                "bot_setup_error": bot_setup_error,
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
            run_async(ensure_bot_ready())
            self.send_json(200, {
                "ok": True,
                "bot_ready": bot is not None and dp is not None,
                "error": None,
                "type": None,
            })
        except Exception as exc:
            log_exception("[DEBUG] bot setup failed", exc)
            self.send_json(200, {
                "ok": False,
                "bot_ready": False,
                "error": bot_setup_error or str(exc),
                "type": bot_setup_error_type or type(exc).__name__,
            })

    def handle_set_webhook(self):
        if not self.check_admin_secret(allow_query=False):
            return

        try:
            run_async(ensure_bot_ready())

            public_url = env("VERCEL_PUBLIC_URL").rstrip("/")
            if not public_url:
                self.send_json(500, {
                    "ok": False,
                    "error": "VERCEL_PUBLIC_URL not configured",
                })
                return

            webhook_secret = env("TELEGRAM_WEBHOOK_SECRET")
            if not webhook_secret:
                self.send_json(500, {
                    "ok": False,
                    "error": "TELEGRAM_WEBHOOK_SECRET not configured",
                })
                return

            webhook_url = f"{public_url}/api/telegram/webhook"
            run_async(bot.set_webhook(
                url=webhook_url,
                secret_token=webhook_secret,
                drop_pending_updates=True,
            ))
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
            run_async(ensure_bot_ready())
            update = update_model.model_validate(data, context={"bot": bot})
            run_async(dp.feed_update(bot, update))
            self.send_json(200, {"ok": True})

        except Exception as exc:
            log_exception("[WEBHOOK] update failed", exc)
            self.send_json(500, {
                "ok": False,
                "error": str(exc),
                "type": type(exc).__name__,
                "bot_setup_error": bot_setup_error,
                "bot_setup_error_type": bot_setup_error_type,
            })

    def handle_cron_promote(self):
        if not self.check_cron_secret():
            return

        try:
            run_async(ensure_bot_ready())
            self.send_json(200, {
                "ok": True,
                "message": "cron endpoint alive",
                "bot_ready": bot is not None and dp is not None,
            })
        except Exception as exc:
            log_exception("[CRON] failed", exc)
            self.send_json(500, {
                "ok": False,
                "error": str(exc),
                "type": type(exc).__name__,
                "bot_setup_error": bot_setup_error,
                "bot_setup_error_type": bot_setup_error_type,
            })
