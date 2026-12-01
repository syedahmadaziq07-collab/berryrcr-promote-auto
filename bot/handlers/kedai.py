"""
handlers/kedai.py — Menu Kedai.
Main menu guna Reply Keyboard. Topup guna Inline Keyboard (5 langkah).
"""

import os
import logging
import uuid
from aiogram.filters import StateFilter
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from config import ADMIN_ID, USERBOT_PRICE, WEBSITE_URL, COIN_PLANS, COIN_TOPUP_PACKAGES
from services.order_notifier import notify_new_order
from keyboards import (
    kedai_menu_kb,
    buy_userbot_lifetime_kb,
    beli_userbot_plans_kb,
    tambah_bulan_plans_kb,
    beli_userbot_confirm_kb,
    main_menu_kb,
    topup_packages_inline_kb,
    topup_order_summary_kb,
    topup_payment_kb,
    topup_request_admin_kb,
    plan_duration_kb,
)

router = Router()
logger = logging.getLogger(__name__)

# _HERE  = bot/
# _ROOT  = project root  (workspace/)
_HERE   = os.path.dirname(os.path.dirname(__file__))
_ROOT   = os.path.dirname(_HERE)
QR_PATH = os.path.join(_ROOT, "assets", "payment", "qr.jpg")


def _ensure_qr_dir() -> None:
    """Pastikan folder assets/payment wujud. Log amaran jika QR belum diupload."""
    # Vercel deployment filesystem is read-only; no directory creation at import.
    if not os.path.exists(QR_PATH):
        logger.warning(
            "QR image tidak dijumpai: %s — admin perlu upload gambar QR ke assets/payment/qr.jpg",
            QR_PATH,
        )


_ensure_qr_dir()


# ─────────────────────────────────────────────
# FSM States
# ─────────────────────────────────────────────

class TopupFSM(StatesGroup):
    waiting_receipt = State()


class BeliUserbotFSM(StatesGroup):
    pass   # Tidak digunakan lagi — flow kini sepenuhnya inline callback


class SendCoinsFSM(StatesGroup):
    waiting_target = State()
    waiting_amount = State()


class GiftUserbotFSM(StatesGroup):
    waiting_target = State()


# ─────────────────────────────────────────────
# Helper — bina teks info Kedai
# ─────────────────────────────────────────────

async def _kedai_text(uid: int) -> str:
    try:
        balance = await db.get_wallet(uid)
    except Exception as e:
        logger.error("get_wallet gagal uid=%s: %s", uid, e)
        balance = 0

    try:
        userbot_rec = await db.get_userbot(uid)   # canonical source
        ub_id       = userbot_rec.get("userbot_id", "") if userbot_rec else ""
        ub_display  = f"`{ub_id}`" if ub_id else "Tiada"
    except Exception as e:
        logger.error("get_userbot gagal uid=%s: %s", uid, e)
        ub_display = "Tiada"

    try:
        sub  = await db.get_active_subscription(uid)
        plan = sub["plan"] if sub else "Tiada"
    except Exception as e:
        logger.error("get_active_subscription gagal uid=%s: %s", uid, e)
        plan = "Tiada"

    return (
        "🛒 *Shop Zone*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"🪙 Coin Balance:\n*{balance:,} Syiling*\n\n"
        f"🤖 Your Userbot ID:\n{ub_display}\n\n"
        f"📦 Active Plan:\n*{plan}*\n\n"
        "━━━━━━━━━━━━━━━\n\n"
        "Status: Servis belum dibuka untuk pembelian baharu.\n\n"
        "• Semak pakej reload dan pesanan lama\n"
        "• Semak wallet dan leaderboard\n"
        "• Pembelian, gift dan renewal belum tersedia\n\n"
        "━━━━━━━━━━━━━━━"
    )


# ─────────────────────────────────────────────
# ⬅️ KEMBALI — dari FSM state → balik ke Kedai
# ─────────────────────────────────────────────

@router.message(TopupFSM.waiting_receipt,      F.text == "⬅️ Kembali")
@router.message(SendCoinsFSM.waiting_target,   F.text == "⬅️ Kembali")
@router.message(SendCoinsFSM.waiting_amount,   F.text == "⬅️ Kembali")
@router.message(GiftUserbotFSM.waiting_target, F.text == "⬅️ Kembali")
async def cancel_kedai_fsm(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🏠 *Home*\n\nPilih menu korang 👇",
        parse_mode="Markdown",
        reply_markup=main_menu_kb(),
    )


@router.message(F.text == "⬅️ Kembali")
async def msg_kembali(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🏠 *Home*\n\nPilih menu korang 👇",
        parse_mode="Markdown",
        reply_markup=main_menu_kb(),
    )


# ─────────────────────────────────────────────
# 🛒 KEDAI — Entry Point
# ─────────────────────────────────────────────

@router.message(F.text == "🛒 Shop Zone")
async def msg_kedai(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    try:
        text = await _kedai_text(uid)
        await message.answer(text, parse_mode="Markdown", reply_markup=kedai_menu_kb())
    except Exception as e:
        logger.error("msg_kedai error uid=%s: %s", uid, e)
        await message.answer("⚠️ Something went wrong. Try again.", reply_markup=main_menu_kb())


# ─────────────────────────────────────────────
# 🏆 PAPAN PENDAHULU
# ─────────────────────────────────────────────

@router.message(F.text == "🏆 Top Leaderboard")
async def msg_leaderboard(message: Message):
    leaders = await db.get_leaderboard(limit=10)

    if not leaders:
        await message.answer(
            "🏆 *Leaderboard*\n\nNo data yet. Be the first! 💪",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        return

    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
    lines  = []
    for i, entry in enumerate(leaders):
        user_id = entry["user_id"]
        total   = entry["total"]
        user    = await db.get_user_by_id(user_id)
        name    = user["full_name"] if user else str(user_id)
        lines.append(f"{medals[i]} {i + 1}. {name} — *{total:,} syiling*")

    text = "🏆 *Leaderboard*\n━━━━━━━━━━━━━━━\n\n" + "\n".join(lines)
    await message.answer(text, parse_mode="Markdown", reply_markup=kedai_menu_kb())


# ─────────────────────────────────────────────
# 💳 TOPUP SYILING — Langkah 1: Papar pakej (Inline Keyboard)
# ─────────────────────────────────────────────

# Paid-service maintenance: keep existing receipts and refund/support paths available.
# Do not collect new money until account-security and service-readiness checks pass.
PAYMENT_MAINTENANCE = "Pembelian baharu ditutup sementara. Jika sudah bayar, hubungi admin untuk semakan."

def _owner_payment_allowed(user_id, chat):
    return bool(ADMIN_ID and user_id == ADMIN_ID and chat and chat.type == "private" and chat.id == ADMIN_ID)


def _reload_catalog_text(owner=False):
    lines = ["💳 Reload Syiling", "", "Pakej rasmi:"]
    for pkg in COIN_TOPUP_PACKAGES:
        lines.append(f"• {pkg['coins']:,} Syiling — RM{pkg['price_rm']:.2f}")
    if owner:
        lines.extend(["", "QR dan wallet sebenar tersedia kepada owner untuk pengesahan.", "Userbot dan promosi belum aktif. Jangan buat bayaran jika tidak mahu reload sebenar."])
    else:
        lines.extend(["", "Pembayaran baharu belum tersedia. Tiada bayaran diperlukan.", "Jika sudah bayar sebelum ini, hubungi admin untuk semakan."])
    return "\n".join(lines)


async def _show_open_order(message, bot, order, state, owner_payment=False):
    oid = order["order_id"]
    status = order["status"]
    if status == "waiting_approval":
        await message.answer(f"Resit pesanan {oid} sedang disemak admin.")
        return
    if status == "awaiting_receipt":
        await state.set_state(TopupFSM.waiting_receipt)
        await message.answer(f"Pesanan {oid}: sila hantar gambar resit pembayaran.")
        return
    if owner_payment:
        if not os.path.isfile(QR_PATH):
            await message.answer("QR tidak ditemui. Jangan bayar. Boleh batalkan pesanan.", reply_markup=topup_payment_kb(oid))
            return
        await message.answer_photo(FSInputFile(QR_PATH), caption=f"Order {oid}\n{order['coins']:,} Syiling | RM{float(order['amount_rm']):.2f}\nBayaran sebenar; userbot dan promosi masih belum aktif. Hanya bayar jika mahu reload sebenar.", reply_markup=topup_payment_kb(oid))
        return
    # Existing pending orders: no new payment during maintenance.
    await message.answer(
        f"Pesanan terdahulu {oid}. Jika sudah bayar, tekan Saya Sudah Bayar. "
        "Jika belum bayar, boleh batalkan pesanan.",
        reply_markup=topup_payment_kb(oid),
    )


@router.message(F.text == "💳 Reload Syiling")
async def msg_topup(message: Message, state: FSMContext, bot: Bot):
    try:
        order = await db.get_open_topup(message.from_user.id)
        if order:
            await _show_open_order(message, bot, order, state, _owner_payment_allowed(message.from_user.id, message.chat))
        else:
            await state.clear()
            await message.answer(_reload_catalog_text(_owner_payment_allowed(message.from_user.id, message.chat)), reply_markup=topup_packages_inline_kb())
    except Exception:
        logger.exception("Reload lookup failed")
        await message.answer("Ralat semakan pesanan. Sila hubungi admin.")


@router.callback_query(F.data.startswith("topup_pkg:"))
async def cb_topup_pkg(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    try:
        _, coins_raw, _ = callback.data.split(":")
        coins = int(coins_raw)
        pkg = next(p for p in COIN_TOPUP_PACKAGES if p["coins"] == coins)
    except (ValueError, StopIteration):
        await callback.message.answer("Pakej tidak sah. Pilih Reload Syiling semula.")
        return
    amount = pkg["price_rm"]
    owner = _owner_payment_allowed(callback.from_user.id, callback.message.chat)
    text = (
        f"🧾 Order Summary\n━━━━━━━━━━━━━━━\n\n"
        f"Item: Coin Reload\nPackage: {coins:,} Syiling\n"
        f"Price: RM{amount:.2f}\nTotal: RM{amount:.2f}\n\n"
        + ("QR sebenar untuk owner. Userbot dan promosi belum tersedia." if owner else "Pembayaran belum tersedia. Jangan buat bayaran sehingga servis dibuka.")
    )
    await callback.message.edit_text(text, reply_markup=topup_order_summary_kb(coins, amount))


@router.callback_query(F.data.startswith("topup_proceed:"))
async def cb_topup_proceed(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    uid = callback.from_user.id
    owner = _owner_payment_allowed(uid, callback.message.chat)
    try:
        order = await db.get_open_topup(uid)
        if order:
            await _show_open_order(callback.message, bot, order, state, owner)
            return
        if not owner:
            await callback.message.answer(PAYMENT_MAINTENANCE, reply_markup=kedai_menu_kb())
            return
        if not os.path.isfile(QR_PATH):
            await callback.message.answer("QR tidak ditemui. Tiada order dibuat.")
            return
        try:
            _, raw_coins, _ = callback.data.split(":")
            coins = int(raw_coins)
            if not any(p["coins"] == coins for p in COIN_TOPUP_PACKAGES):
                raise ValueError()
        except ValueError:
            await callback.message.answer("Pakej tidak sah. Pilih semula.")
            return
        order = await db.open_topup(uid, callback.from_user.username or str(uid), coins, "ORD" + uuid.uuid4().hex[:12].upper())
        if not order:
            await callback.message.answer("Order tidak dapat disahkan. Jangan bayar.")
            return
        await _show_open_order(callback.message, bot, order, state, True)
    except Exception as exc:
        logger.error("Topup lookup or creation failed: %s", type(exc).__name__)
        await callback.message.answer("Ralat semakan pesanan. Jangan bayar sehingga order disahkan.")


@router.callback_query(F.data.startswith("topup_paid:"))
async def cb_topup_paid(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    try:
        oid = callback.data.split(":", 1)[1]
        order = await db.transition_topup(oid, callback.from_user.id, "paid")
        if not order:
            await callback.message.answer("Pesanan tidak sah atau sudah diproses. Hubungi admin jika sudah bayar.")
            return
        await state.set_state(TopupFSM.waiting_receipt)
        await callback.message.answer(f"Pesanan {oid}: sila hantar gambar resit.")
    except Exception:
        logger.exception("Topup paid transition failed")
        await callback.message.answer("Gagal semak pesanan. Jangan bayar sekali lagi; hubungi admin.")


@router.message(StateFilter(None, TopupFSM.waiting_receipt), F.photo)
async def process_topup_receipt(message: Message, state: FSMContext, bot: Bot):
    uid = message.from_user.id
    try:
        order = await db.get_open_topup(uid)
    except Exception:
        logger.exception("Receipt order lookup failed")
        await message.answer("Gagal semak pesanan. Sila cuba semula atau hubungi admin.")
        return
    if not order or order["status"] != "awaiting_receipt":
        if await state.get_state() == TopupFSM.waiting_receipt.state:
            await message.answer("Tiada pesanan menunggu resit. Semak Reload Syiling atau hubungi admin.")
            return
        raise SkipHandler()
    oid = order["order_id"]
    receipt = message.photo[-1].file_id
    try:
        saved = await db.transition_topup(oid, uid, "receipt", receipt)
        if not saved:
            await message.answer("Resit tidak disimpan atau pesanan sudah diproses. Semak status.")
            return
    except Exception:
        logger.exception("Receipt persistence failed")
        await message.answer("Resit gagal disimpan. Jangan bayar sekali lagi. Cuba hantar gambar semula.")
        return
    await state.clear()
    coins, amount = int(saved["coins"]), float(saved["amount_rm"])
    try:
        await bot.send_photo(
            ADMIN_ID, receipt,
            caption=f"NEW TOPUP REQUEST\nOrder: {oid}\nUser: {uid}\nRM{amount:.2f} | {coins} Syiling\nSemak transaksi bank sebenar sebelum approve.",
            reply_markup=topup_request_admin_kb(oid, uid, coins, amount),
        )
    except Exception:
        logger.exception("Receipt saved; admin notification failed")
        await message.answer(f"Resit {oid} disimpan. Hubungi admin kerana notifikasi mungkin gagal.")
        return
    await message.answer(f"Resit {oid} diterima dan sedang disemak admin.", reply_markup=kedai_menu_kb())


@router.message(TopupFSM.waiting_receipt)
async def process_topup_receipt_invalid(message: Message):
    await message.answer("Sila hantar resit sebagai gambar. Jika sudah bayar, jangan batalkan tanpa semakan admin.")


@router.callback_query(F.data.startswith("topup_cancel:"))
async def cb_cancel_specific_topup(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    try:
        oid = callback.data.split(":", 1)[1]
        order = await db.transition_topup(oid, callback.from_user.id, "cancel")
        if not order:
            await callback.message.answer("Pesanan tidak boleh dibatalkan. Jika sudah bayar, hubungi admin.")
            return
        await state.clear()
        await callback.message.answer(f"Pesanan {oid} dibatalkan.", reply_markup=kedai_menu_kb())
    except Exception:
        logger.exception("Order cancellation failed")
        await callback.message.answer("Pembatalan gagal. Semak status dengan admin.")


@router.callback_query(F.data == "topup_cancel")
async def cb_topup_cancel(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("Menu ditutup. Semak Reload Syiling untuk pesanan sedia ada.", reply_markup=kedai_menu_kb())


@router.message(F.text == "🛍 Buy Userbot")
async def msg_beli_userbot(message: Message, state: FSMContext):
    await state.clear()
    uid         = message.from_user.id
    userbot_rec = await db.get_userbot(uid)

    logger.info("beli_userbot: open menu uid=%s has_userbot=%s", uid, bool(userbot_rec))

    if userbot_rec:
        ub_id = userbot_rec.get("userbot_id", "")
        sub   = await db.get_active_subscription(uid)
        plan  = sub["plan"] if sub else "Tiada"
        await message.answer(
            "🤖 *You Already Have a Userbot*\n\n"
            f"🆔 Userbot ID: `{ub_id}`\n"
            f"📦 Active Plan: *{plan}*\n\n"
            "One account, one userbot je.\n"
            "Guna menu *📚 Buat Userbot* untuk manage userbot korang.\n"
            "Nak aktifkan plan? Guna *🛠️ Setup Month & Plan*.",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        return

    balance = await db.get_wallet(uid)
    text = (
        "🛍 *Beli Userbot*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"💰 Balance korang: *{balance:,} Syiling*\n\n"
        "🤖 *Userbot — 300 Syiling (Lifetime)*\n\n"
        "✅ 1 slot userbot kekal\n"
        "✅ Tiada expiry date\n"
        "✅ Bayar sekali, milik selamanya\n"
        "✅ Boleh sambung akaun Telegram sendiri\n\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 _Nak auto promote? Aktifkan PLUS/PRO berasingan_\n"
        "_via 🛠️ Setup Month & Plan selepas beli userbot._"
    )
    await message.answer(text, parse_mode="Markdown", reply_markup=buy_userbot_lifetime_kb())


# ─────────────────────────────────────────────
# 🛍 BELI USERBOT — Confirm: Proses Bayaran (Lifetime, no plan)
# In-memory lock: blocks double-tap / concurrent confirm
# ─────────────────────────────────────────────
_processing_buy_confirm: set[int] = set()


@router.callback_query(F.data == "buy_userbot_lifetime_confirm")
async def cb_buy_userbot_lifetime_confirm(callback: CallbackQuery):
    await callback.answer(PAYMENT_MAINTENANCE, show_alert=True)
    return
    uid = callback.from_user.id

    if uid in _processing_buy_confirm:
        await callback.answer("⚠️ Purchase sedang diproses... sila tunggu.", show_alert=True)
        logger.warning("[BUY_USERBOT] duplicate_click_blocked | uid=%s", uid)
        return

    await callback.answer("⏳ Memproses...")
    _processing_buy_confirm.add(uid)

    logger.info("[BUY_USERBOT] purchase_started | uid=%s", uid)

    try:
        success, userbot_id = await db.buy_userbot_only(uid)

        if not success:
            if userbot_id:
                logger.warning("[BUY_USERBOT] already_has_userbot | uid=%s | ub=%s", uid, userbot_id)
                await callback.message.edit_text(
                    f"⚠️ *Anda sudah ada userbot.*\n\n"
                    f"🆔 Userbot ID: `{userbot_id}`\n\n"
                    "Guna *📚 Buat Userbot* untuk manage userbot korang.",
                    parse_mode="Markdown",
                )
            else:
                balance = await db.get_wallet(uid)
                logger.warning("[BUY_USERBOT] insufficient | uid=%s | balance=%d", uid, balance)
                await callback.message.edit_text(
                    f"❌ *Baki tidak cukup!*\n\n"
                    f"Need: *300 Syiling*\n"
                    f"Balance: *{balance:,} Syiling*\n\n"
                    "Reload dulu via 💳 Reload Syiling.",
                    parse_mode="Markdown",
                )
            return

        logger.info("[BUY_USERBOT] purchase_success | uid=%s | userbot_id=%s", uid, userbot_id)

        await callback.message.edit_text(
            "✅ *Userbot Berjaya Dibeli!*\n"
            "━━━━━━━━━━━━━━━\n\n"
            f"🤖 Userbot ID:\n`{userbot_id}`\n\n"
            "🔑 *Lifetime* — tiada expiry date\n"
            "🪙 *300 Syiling* ditolak dari wallet\n\n"
            "━━━━━━━━━━━━━━━\n"
            "⚠️ *Simpan Userbot ID korang!*\n"
            "_Gunakan untuk recover akses jika akaun kena limit/banned._\n\n"
            "Next steps:\n"
            "1️⃣ *📚 Buat Userbot* — connect akaun Telegram\n"
            "2️⃣ *🛠️ Setup Month & Plan* — aktifkan PLUS/PRO\n"
            "3️⃣ *⚙️ Control Panel* — setup group & mesej\n"
            "4️⃣ Tekan 🚀 Start Promote!",
            parse_mode="Markdown",
        )
        await callback.message.answer(
            "⚡ You're back at Shop Zone:",
            reply_markup=kedai_menu_kb(),
        )

    except Exception as exc:
        logger.exception("[BUY_USERBOT] purchase_failed (exception) | uid=%s | error=%s", uid, exc)
        try:
            await callback.message.edit_text(
                "⚠️ *Ralat semasa memproses purchase.*\n\nSila cuba lagi atau hubungi @berryrcr.",
                parse_mode="Markdown",
            )
        except Exception:
            pass

    finally:
        _processing_buy_confirm.discard(uid)


# ─────────────────────────────────────────────
# 🛍 BELI USERBOT — Batal / Kembali ke senarai pelan
# ─────────────────────────────────────────────

@router.callback_query(F.data == "beli_userbot_cancel")
async def cb_beli_userbot_cancel(callback: CallbackQuery):
    await callback.answer("❌ Dibatalkan.")
    uid = callback.from_user.id
    try:
        await callback.message.delete()
    except Exception:
        pass
    text = await _kedai_text(uid)
    await callback.message.answer(text, parse_mode="Markdown", reply_markup=kedai_menu_kb())


@router.callback_query(F.data == "beli_userbot_back")
async def cb_beli_userbot_back(callback: CallbackQuery):
    await callback.answer()
    uid     = callback.from_user.id
    balance = await db.get_wallet(uid)
    logger.info("beli_userbot_back: uid=%s kembali ke tawaran userbot", uid)
    text = (
        "🛍 *Beli Userbot*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"💰 Balance korang: *{balance:,} Syiling*\n\n"
        "🤖 *Userbot — 300 Syiling (Lifetime)*\n\n"
        "✅ 1 slot userbot kekal\n"
        "✅ Tiada expiry date\n"
        "✅ Bayar sekali, milik selamanya\n"
        "✅ Boleh sambung akaun Telegram sendiri\n\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 _Nak auto promote? Aktifkan PLUS/PRO berasingan_\n"
        "_via 🛠️ Setup Month & Plan selepas beli userbot._"
    )
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=buy_userbot_lifetime_kb())


# ─────────────────────────────────────────────
# 📤 HANTAR SYILING
# ─────────────────────────────────────────────

@router.message(F.text == "📤 Send Syiling")
async def msg_hantar_syiling(message: Message, state: FSMContext):
    await state.clear()
    uid     = message.from_user.id
    balance = await db.get_wallet(uid)

    if balance == 0:
        await message.answer(
            "⚠️ Coin balance korang kosong!\n\nReload dulu via 💳 Topup Syiling.",
            reply_markup=kedai_menu_kb(),
        )
        return

    await message.answer(
        "📤 *Send Syiling*\n\n"
        f"Your balance: *{balance:,} Syiling*\n\n"
        "Enter *Telegram ID* of the receiver:\n"
        "_(Receiver mesti pernah guna bot ni)_\n\n"
        "_Press 🏠 Laman Utama to cancel._",
        parse_mode="Markdown",
        reply_markup=kedai_menu_kb(),
    )
    await state.set_state(SendCoinsFSM.waiting_target)


@router.message(SendCoinsFSM.waiting_target)
async def process_send_target(message: Message, state: FSMContext):
    text = message.text.strip() if message.text else ""

    if not text.isdigit():
        await message.answer(
            "⚠️ Masukkan Telegram ID yang valid (nombor je).\n"
            "e.g. `123456789`\n\n"
            "_Press 🏠 Laman Utama to cancel._",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        return

    target_id = int(text)
    if target_id == message.from_user.id:
        await message.answer(
            "⚠️ Tak boleh send dekat diri sendiri lah.",
            reply_markup=kedai_menu_kb(),
        )
        return

    target = await db.get_user_by_id(target_id)
    if not target:
        await message.answer(
            "⚠️ User not found. Make sure penerima pernah guna bot ni.",
            reply_markup=kedai_menu_kb(),
        )
        return

    await state.update_data(target_id=target_id, target_name=target["full_name"])
    await state.set_state(SendCoinsFSM.waiting_amount)
    await message.answer(
        f"✅ Receiver: *{target['full_name']}* (`{target_id}`)\n\n"
        "Enter *amount* to send:\n\n"
        "_Press 🏠 Laman Utama to cancel._",
        parse_mode="Markdown",
        reply_markup=kedai_menu_kb(),
    )


@router.message(SendCoinsFSM.waiting_amount)
async def process_send_amount(message: Message, state: FSMContext):
    text = message.text.strip() if message.text else ""
    if not text.isdigit() or int(text) <= 0:
        await message.answer(
            "⚠️ Invalid amount — nombor positif je.",
            reply_markup=kedai_menu_kb(),
        )
        return

    amount  = int(text)
    uid     = message.from_user.id
    balance = await db.get_wallet(uid)

    if amount > balance:
        await message.answer(
            f"⚠️ Baki tak cukup!\n\nBalance korang: *{balance:,} Syiling*",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        return

    data        = await state.get_data()
    target_id   = data["target_id"]
    target_name = data["target_name"]

    try:
        ok = await db.transfer_coins(uid, target_id, amount, "Hadiah syiling")
    except Exception:
        logger.exception("Wallet transfer result uncertain")
        await state.clear()
        await message.answer("Status pindahan belum dapat disahkan. Semak baki dan hubungi admin sebelum ulang.")
        return
    await state.clear()

    if ok:
        await message.answer(
            f"✅ *{amount:,} Syiling sent!*\n\n"
            f"To: *{target_name}* (`{target_id}`)\n"
            f"Balance korang: *{balance - amount:,} Syiling*",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
    else:
        await message.answer(
            "❌ Failed to send. Try again.",
            reply_markup=kedai_menu_kb(),
        )


# ─────────────────────────────────────────────
# 🎁 GIFT USERBOT
# ─────────────────────────────────────────────

@router.message(F.text == "🎁 Gift Userbot")
async def msg_gift_userbot(message: Message, state: FSMContext):
    await state.clear()
    uid         = message.from_user.id
    userbot_rec = await db.get_userbot(uid)   # canonical source
    ub_id       = userbot_rec.get("userbot_id", "") if userbot_rec else ""

    if not ub_id:
        await message.answer(
            "⚠️ Korang takde userbot lagi!\n\n"
            "Buy userbot dulu via 🛍 Beli Userbot.",
            reply_markup=kedai_menu_kb(),
        )
        return

    await message.answer(
        "🎁 *Gift Userbot*\n\n"
        f"Your Userbot ID: `{ub_id}`\n\n"
        "Enter *Telegram ID* of the receiver:\n"
        "_(Receiver mesti pernah guna bot ni)_\n\n"
        "_Press 🏠 Laman Utama to cancel._",
        parse_mode="Markdown",
        reply_markup=kedai_menu_kb(),
    )
    await state.set_state(GiftUserbotFSM.waiting_target)


@router.message(GiftUserbotFSM.waiting_target)
async def process_gift_target(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Gift Userbot ditutup sementara untuk keselamatan pemilikan akaun.")
    return
    text = message.text.strip() if message.text else ""
    if not text.isdigit():
        await message.answer(
            "⚠️ Masukkan Telegram ID yang valid (nombor je).\n\n"
            "_Press 🏠 Laman Utama to cancel._",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        return

    target_id = int(text)
    uid       = message.from_user.id

    if target_id == uid:
        await message.answer(
            "⚠️ Tak boleh gift dekat diri sendiri lah.",
            reply_markup=kedai_menu_kb(),
        )
        return

    target = await db.get_user_by_id(target_id)
    if not target:
        await message.answer(
            "⚠️ User not found. Make sure penerima pernah guna bot ni.",
            reply_markup=kedai_menu_kb(),
        )
        return

    target_ub = await db.get_userbot(target_id)  # canonical check
    if target_ub:
        await message.answer(
            f"⚠️ *{target['full_name']}* dah ada userbot sendiri.",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )
        await state.clear()
        return

    my_ub = await db.get_userbot(uid)
    ub_id = my_ub.get("userbot_id", "—") if my_ub else "—"

    await db.transfer_userbot_session(uid, target_id)
    await state.clear()

    await message.answer(
        f"🎁 *Userbot Successfully Gifted!*\n\n"
        f"🆔 Userbot ID: `{ub_id}`\n"
        f"New owner: *{target['full_name']}* (`{target_id}`)\n\n"
        "Userbot korang dah dipindahkan. 🙌",
        parse_mode="Markdown",
        reply_markup=kedai_menu_kb(),
    )


# ─────────────────────────────────────────────
# 🏠 LAMAN UTAMA
# ─────────────────────────────────────────────

@router.message(F.text == "🏠 Back To Home")
async def msg_laman_utama(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🏠 *Home*\n\nPilih menu korang 👇",
        parse_mode="Markdown",
        reply_markup=main_menu_kb(),
    )


# ─────────────────────────────────────────────
# ⏳ TAMBAH BULAN — Langkah 1: Pilih Plan
# ─────────────────────────────────────────────

@router.message(F.text == "🛠️ Setup Month & Plan")
async def msg_tambah_bulan(message: Message, state: FSMContext):
    uid = message.from_user.id
    try:
        await state.clear()
        userbot_rec = await db.get_userbot(uid)

        if not userbot_rec:
            await message.answer(
                "⚠️ *Korang belum ada Userbot!*\n\n"
                "Beli userbot dulu dekat 🛍️ Buy Userbot baru boleh tambah bulan.",
                parse_mode="Markdown",
                reply_markup=kedai_menu_kb(),
            )
            return

        balance = await db.get_wallet(uid)
        sub     = await db.get_active_subscription(uid)

        if sub:
            plan_now = sub.get("plan", "—")
            expires  = sub.get("expires_at", "")
            if expires:
                try:
                    from datetime import datetime, timezone, timedelta
                    _MY_TZ = timezone(timedelta(hours=8))
                    if isinstance(expires, str):
                        expires = expires.replace("Z", "+00:00")
                        exp_dt  = datetime.fromisoformat(expires).astimezone(_MY_TZ)
                    else:
                        exp_dt  = expires.astimezone(_MY_TZ)
                    expires_display = exp_dt.strftime("%d %b %Y")
                except Exception:
                    expires_display = str(expires)[:10]
            else:
                expires_display = "—"
            status_line = (
                f"📦 Plan Semasa: *{plan_now}*\n"
                f"📅 Tamat: *{expires_display}*\n\n"
            )
        else:
            status_line = "📦 Plan Semasa: *Tiada*\n\n"

        text = (
            "🛠️ *Setup Month & Plan*\n"
            "━━━━━━━━━━━━━━━\n\n"
            f"{status_line}"
            f"💰 Wallet: *{balance:,} Syiling*\n\n"
            "💎 *PLAN PLUS — 300 Syiling / bulan*\n"
            "Perfect untuk normal daily promote 🔥\n"
            "• Max 3 saved promote message\n"
            "• Basic auto promote system\n"
            "• Standard safe mode protection\n"
            "• Smooth untuk casual seller\n"
            "• Easy & simple setup\n\n"
            "━━━━━━━━━━━━━━━\n\n"
            "🚀 *PLAN PRO — 600 Syiling / bulan*\n"
            "Built untuk serious seller & heavy promote ⚡\n"
            "• Unlimited rotate message\n"
            "• Smarter auto promote system\n"
            "• Better anti-flood & safe mode\n"
            "• More stable untuk banyak group\n"
            "• Faster & cleaner promote performance\n"
            "• Future premium feature unlock 🔥\n\n"
            "━━━━━━━━━━━━━━━\n"
            "Pilih plan yang sesuai untuk bisnes kau 👇"
        )
        await message.answer(text, parse_mode="Markdown", reply_markup=tambah_bulan_plans_kb())

    except Exception as e:
        logger.exception("msg_tambah_bulan error uid=%s: %s", uid, e)
        await message.answer(
            "❌ *Ralat semasa load menu.*\n\nSila cuba lagi atau hubungi @berryrcr.",
            parse_mode="Markdown",
            reply_markup=kedai_menu_kb(),
        )


# ─────────────────────────────────────────────
# ⏳ TAMBAH BULAN — Langkah 2: Pilih Plan → Pilih Tempoh
# ─────────────────────────────────────────────

_PLAN_ICON_RENEW  = {"PLUS": "⚡ PLUS", "PRO": "👑 PRO"}
_PLAN_COINS_RENEW = {"PLUS": 300, "PRO": 600}


@router.callback_query(F.data.startswith("buy_plan_select_renew:"))
async def cb_tambah_bulan_plan_select(callback: CallbackQuery):
    await callback.answer()
    plan_key = callback.data.split(":")[1].upper()

    if plan_key not in _PLAN_COINS_RENEW:
        await callback.answer("⚠️ Pelan tidak sah.", show_alert=True)
        return

    icon            = _PLAN_ICON_RENEW.get(plan_key, plan_key)
    coins_per_month = _PLAN_COINS_RENEW[plan_key]

    text = (
        "🗓️ *Pilih Tempoh*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"Plan: *{icon}*\n"
        f"Rate: *{coins_per_month:,} Syiling / bulan*\n\n"
        "Berapa bulan korang nak tambah? 👇"
    )
    await callback.message.edit_text(
        text, parse_mode="Markdown",
        reply_markup=plan_duration_kb(plan_key, "renew"),
    )


@router.callback_query(F.data == "tambah_bulan_plan_back")
async def cb_tambah_bulan_plan_back(callback: CallbackQuery):
    await callback.answer()
    uid     = callback.from_user.id
    balance = await db.get_wallet(uid)
    sub     = await db.get_active_subscription(uid)
    plan_now = sub.get("plan", "—") if sub else "Tiada"
    text = (
        "⏳ *Tambah Bulan*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"📦 Plan Semasa: *{plan_now}*\n"
        f"💰 Wallet: *{balance:,} Syiling*\n\n"
        "Pilih plan yang korang nak aktifkan:"
    )
    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=tambah_bulan_plans_kb())


@router.callback_query(F.data == "goto_kedai_renew")
async def cb_goto_kedai_renew(callback: CallbackQuery, state: FSMContext):
    """Renew button from expiry notification — send kedai menu directly."""
    await callback.answer()
    await state.clear()
    uid     = callback.from_user.id
    balance = await db.get_wallet(uid)
    sub     = await db.get_active_subscription(uid)

    plan_now = sub.get("plan", "Tiada") if sub else "Tiada"
    expires  = sub.get("expires_at", "") if sub else ""
    if expires:
        try:
            from datetime import datetime, timezone, timedelta
            _MY_TZ = timezone(timedelta(hours=8))
            exp_dt  = datetime.fromisoformat(str(expires).replace("Z", "+00:00")).astimezone(_MY_TZ)
            expires_display = exp_dt.strftime("%d %b %Y")
        except Exception:
            expires_display = str(expires)[:10]
        status_line = f"📦 Plan Semasa: *{plan_now}*\n📅 Tamat: *{expires_display}*\n\n"
    else:
        status_line = "📦 Plan Semasa: *Tiada*\n\n"

    text = (
        "⏳ *Tambah Bulan*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"{status_line}"
        f"💰 Wallet: *{balance:,} Syiling*\n\n"
        "Pilih plan yang korang nak aktifkan:"
    )
    await callback.message.answer(text, parse_mode="Markdown", reply_markup=tambah_bulan_plans_kb())


@router.callback_query(F.data == "tambah_bulan_cancel")
async def cb_tambah_bulan_cancel(callback: CallbackQuery):
    await callback.answer("❌ Dibatalkan.")
    try:
        await callback.message.delete()
    except Exception:
        pass
    uid  = callback.from_user.id
    text = await _kedai_text(uid)
    await callback.message.answer(text, parse_mode="Markdown", reply_markup=kedai_menu_kb())
