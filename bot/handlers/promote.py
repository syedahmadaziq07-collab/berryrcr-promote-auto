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
    # ── Guard: elak spam click race condition ──
    if uid not in _start_locks:
        _start_locks[uid] = asyncio.Lock()

    if _start_locks[uid].locked():
        logger.info(
            "[PROMOTE] promote_loop_skipped_duplicate — uid=%s | start already in progress, skip",
            uid,
        )
        return

    sub = await db.get_active_subscription(uid)
    if not sub:
        await send_fn(
            "⚠️ *Sila aktifkan pelan PLUS/PRO dahulu melalui 📚 Buat Userbot!*",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )
        return

    session = await db.get_session(uid)
    if not session:
        await send_fn(
            "⚠️ *Sila sambungkan akaun Telegram dahulu melalui 📚 Buat Userbot!*",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )
        return

    settings = await db.get_promo_settings(uid)
    userbot_id = session.get("userbot_id") or ""
    broadcast_messages = await db.get_broadcast_messages(userbot_id) if userbot_id else []
    if not broadcast_messages:
        await send_fn(
            "⚠️ *Sila tambah mesej dahulu melalui 📝 Senarai Mesej Sebarkan!*",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )
        return

    groups = await db.get_selected_groups(uid)
    if not groups:
        await send_fn(
            "⚠️ *Sila pilih kumpulan dahulu melalui 👥 Pilih Kumpulan!*",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )
        return

    async with _start_locks[uid]:
        # ── Re-check is_running dalam lock — elak race condition antara 2 request serentak ──
        live_settings = await db.get_promo_settings(uid)
        if live_settings and live_settings.get("is_running"):
            logger.info(
                "[PROMOTE] promote_job_exists — uid=%s | is_running=True, duplicate start dilangkau",
                uid,
            )
            await send_fn(
                "ℹ️ *Promote sudah berjalan!*\n\nTekan 📊 Status untuk semak status semasa.",
                parse_mode="Markdown",
                reply_markup=back_to_menu_kb(),
            )
            return

        delay = (live_settings or settings)["delay_minutes"]
        plan_name = sub["plan"]
        hours = delay // 60
        mins  = delay % 60
        human_delay = f"{hours}j {mins}m" if hours > 0 else f"{mins}m"
        n_targets = len(groups)

        # ── 1. Set running + daftar scheduler / Vercel mode ──
        await db.set_promo_running(uid, True)

        if is_vercel():
            # Vercel mode: tiada APScheduler — cron /api/cron/promote kendalikan kitaran
            logger.info(
                "[PROMOTE] Vercel mode — uid=%s | %d target | delay=%dm | "
                "APScheduler dilangkau, cron akan kendalikan kitaran berkala",
                uid, n_targets, delay,
            )
        else:
            # Server biasa / Northflank: guna APScheduler seperti biasa
            scheduler_service.start_promo_job(uid, delay_minutes=delay)
            logger.info(
                "[PROMOTE] promote_loop_started — uid=%s | %d target | delay=%dm",
                uid, n_targets, delay,
            )

        # ── 2. Reply serta-merta untuk maklumkan user ──
        await send_fn(
            f"🚀 *Promote Dimulakan!*\n\n"
            f"📋 Pelan: *{plan_name}*\n"
            f"🎯 Target: *{n_targets} kumpulan/channel*\n"
            f"⏱️ Jarak Masa: *setiap {human_delay}*\n\n"
            f"⏳ _Menghantar mesej pertama serta-merta..._\n\n"
            f"⚠️ _Auto-promote boleh menyebabkan akaun anda dihadkan oleh Telegram. "
            f"Gunakan dengan berhati-hati._",
            parse_mode="Markdown",
            reply_markup=back_to_menu_kb(),
        )

        # ── 3. Hantar mesej pertama ──
        logger.info("[PROMOTE] uid=%s | Mencipta immediate send task...", uid)
        if is_vercel():
            # Vercel serverless: await terus — background task tidak dijamin selesai
            # sebelum proses dimatikan. User sudah terima reply di atas (step 2),
            # jadi kelewatan hantar promote tidak kelihatan oleh user.
            await scheduler_service.run_promo_once_for_user(
                uid, is_immediate=True, delay_minutes=delay
            )
        else:
            asyncio.create_task(scheduler_service.run_promo_now(uid, delay_minutes=delay))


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
