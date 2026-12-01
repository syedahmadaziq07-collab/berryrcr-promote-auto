import asyncio
import logging
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
import database as db
from keyboards import back_to_menu_kb
from services import scheduler_service
from utils.runtime import is_vercel

logger = logging.getLogger(__name__)
router = Router()

# Per-user lock — elak race condition spam click "Mula Promote"
_start_locks: dict[int, asyncio.Lock] = {}


async def _do_start_promote(uid: int, send_fn):
    await send_fn("Promosi dihentikan sementara. Sambungan akaun lama tidak digunakan sehingga semakan keselamatan selesai.")


async def _do_stop_promote(uid: int, send_fn):
    settings = await db.get_promo_settings(uid)

    if not settings or not settings.get("is_running"):
        await send_fn(
            "ℹ️ *Promote tidak sedang berjalan.*\n\nTekan 🚀 Mula Promote untuk mulakan.",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )
        return

    await db.set_promo_running(uid, False)
    if not is_vercel():
        scheduler_service.stop_promo_job(uid)
    else:
        # Vercel: tiada APScheduler job — bersihkan rotation state sahaja
        scheduler_service._promo_rotation.pop(uid, None)

    await send_fn(
        "⏹️ *Promote Dihentikan*\n\n"
        "Semua promosi automatik telah dihentikan.\n"
        "Tekan 🚀 Mula Promote untuk memulakan semula.",
        parse_mode="Markdown",
        reply_markup=back_to_menu_kb(),
    )


# ─────────────────────────────────────────────
# Reply keyboard triggers
# ─────────────────────────────────────────────

@router.message(F.text == "🚀 Mula Promote")
async def msg_start_promote(message: Message):
    await _do_start_promote(message.from_user.id, message.answer)


@router.message(F.text == "⏹️ Henti Promote")
async def msg_stop_promote(message: Message):
    await _do_stop_promote(message.from_user.id, message.answer)


# ─────────────────────────────────────────────
# Inline callback handlers
# ─────────────────────────────────────────────

@router.callback_query(F.data == "start_promote")
async def cb_start_promote(callback: CallbackQuery):
    await callback.answer()
    await _do_start_promote(callback.from_user.id, callback.message.answer)


@router.callback_query(F.data == "stop_promote")
async def cb_stop_promote(callback: CallbackQuery):
    await callback.answer()
    await _do_stop_promote(callback.from_user.id, callback.message.answer)
