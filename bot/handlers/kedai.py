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
from aiogram.types import Message, CallbackQuery, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton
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

# Wallet reload is separate from unavailable paid userbot plans.
# All customers must acknowledge current service limitations before a new QR order.
PAYMENT_MAINTENANCE = "Pembelian baharu ditutup sementara. Jika sudah bayar, hubungi admin untuk semakan."

def _payment_allowed(user_id, chat):
    return bool(ADMIN_ID and chat and chat.type == "private" and chat.id == user_id and os.path.isfile(QR_PATH))


def _reload_catalog_text(available=False):
    lines = ["💳 Reload Syiling", "", "Pakej rasmi:"]
    for pkg in COIN_TOPUP_PACKAGES:
        lines.append(f"• {pkg['coins']:,} Syiling — RM{pkg['price_rm']:.2f}")
    if available:
        lines.extend(["", "Reload wallet tersedia. Pembelian userbot, subscription dan auto-promote belum aktif.", "Tiada tarikh pembukaan yang disahkan. Jangan reload untuk membeli pelan sekarang."])
    else:
        lines.extend(["", "Pembayaran baharu belum tersedia. Tiada bayaran diperlukan.", "Jika sudah bayar sebelum ini, hubungi admin untuk semakan."])
    return "\n".join(lines)


async def _show_open_order(message, bot, order, state, payment_available=False):
    oid = order["order_id"]
    status = order["status"]
    if status == "waiting_approval":
        await message.answer(f"Resit pesanan {oid} sedang disemak admin.")
        return
    if status == "awaiting_receipt":
        await state.set_state(TopupFSM.waiting_receipt)
        await message.answer(f"Pesanan {oid}: sila hantar gambar resit pembayaran.")
        return
    if payment_available:
        if not os.path.isfile(QR_PATH):
            await message.answer("QR tidak ditemui. Jangan bayar. Boleh batalkan pesanan.", reply_markup=topup_payment_kb(oid))
            return
        await message.answer_photo(FSInputFile(QR_PATH), caption=f"Order {oid}\n{order['coins']:,} Syiling | RM{float(order['amount_rm']):.2f}\nBayaran sebenar untuk baki wallet sahaja. Userbot, subscription dan auto-promote belum tersedia. Jangan bayar jika tidak mahu menyimpan baki.", reply_markup=topup_payment_kb(oid))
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
            await _show_open_order(message, bot, order, state, _payment_allowed(message.from_user.id, message.chat))
        else:
            await state.clear()
            await message.answer(_reload_catalog_text(_payment_allowed(message.from_user.id, message.chat)), reply_markup=topup_packages_inline_kb())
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
    available = _payment_allowed(callback.from_user.id, callback.message.chat)
    text = (
        f"🧾 Order Summary\n━━━━━━━━━━━━━━━\n\n"
        f"Item: Coin Reload\nPackage: {coins:,} Syiling\n"
        f"Price: RM{amount:.2f}\nTotal: RM{amount:.2f}\n\n"
        + ("Ini hanya reload wallet sebenar. Userbot, subscription dan auto-promote belum boleh dibeli atau digunakan. Tiada tarikh pembukaan disahkan. Teruskan hanya jika anda mahu menyimpan baki walaupun servis belum tersedia." if available else "Pembayaran tidak tersedia dalam chat ini. Jangan buat bayaran.")
    )
    buttons = []
    if available:
        buttons.append([InlineKeyboardButton(text="Saya faham — teruskan reload", callback_data=f"topup_ack:{coins}")])
    buttons.append([InlineKeyboardButton(text="❌ Batal Pesanan", callback_data="topup_cancel")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("topup_ack:") | F.data.startswith("topup_proceed:"))
async def cb_topup_proceed(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    uid = callback.from_user.id
    available = _payment_allowed(uid, callback.message.chat)
    try:
        order = await db.get_open_topup(uid)
        if order:
            await _show_open_order(callback.message, bot, order, state, available)
            return
        if not available:
            await callback.message.answer("Pembayaran tidak tersedia. Gunakan chat peribadi bot atau hubungi admin.", reply_markup=kedai_menu_kb())
            return
        if not callback.data.startswith("topup_ack:"):
            await callback.message.answer("Sila pilih pakej semula dan baca status perkhidmatan sebelum membuat bayaran.", reply_markup=topup_packages_inline_kb())
            return
        if not os.path.isfile(QR_PATH):
            await callback.message.answer("QR tidak ditemui. Tiada order dibuat.")
            return
        try:
            _, raw_coins = callback.data.split(":")
            coins = int(raw_coins)
            if not any(p["coins"] == coins for p in COIN_TOPUP_PACKAGES):
                raise ValueError()
        except ValueError:
            await callback.message.answer("Pakej tidak sah. Pilih semula.")
            return
        await db.ensure_user(uid, callback.from_user.username or "", callback.from_user.full_name or "")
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


async def _show_userbot_purchase_preview(message, uid: int):
    existing = await db.get_userbot(uid)
    buttons = [
        [InlineKeyboardButton(text="👥 Manage Group (percuma)", callback_data="groups_manage")],
        [InlineKeyboardButton(text="✏️ Edit Message (percuma)", callback_data="set_message")],
    ]
    text = (
        "Buy Userbot — akses persediaan percuma\n\n"
        "Harga asal: 300 syiling (lifetime).\n"
        "Pembelian berbayar, subscription dan Auto Promote belum tersedia.\n"
        "Tiada bayaran atau syiling diperlukan untuk persediaan.\n\n"
        "Customer boleh daftar group/channel yang mereka urus dan simpan draf mesej. "
        "Tiada penghantaran automatik atau akses akaun peribadi."
    )
    if existing:
        text += f"\n\nUserbot ID: {existing.get('userbot_id', 'Tiada')}. Slot sedia ada dikekalkan."
    elif ADMIN_ID > 0 and uid == ADMIN_ID:
        text += "\n\nUjian owner: cipta satu slot tanpa bayaran untuk pengesahan identiti sahaja."
        buttons.append([InlineKeyboardButton(text="Cipta slot ujian owner — 0 syiling", callback_data="owner_userbot_trial_confirm")])
    buttons.append([InlineKeyboardButton(text="Kembali", callback_data="beli_userbot_cancel")])
    await message.answer(text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.message(F.text == "🛍 Buy Userbot")
async def msg_beli_userbot(message: Message, state: FSMContext):
    await state.clear()
    if not message.from_user or message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    await _show_userbot_purchase_preview(message, message.from_user.id)


@router.callback_query(F.data == "buy_userbot_lifetime_confirm")
async def cb_buy_userbot_lifetime_confirm(callback: CallbackQuery):
    await callback.answer("Pembelian berbayar belum tersedia. Baki tidak ditolak.", show_alert=True)


@router.callback_query(F.data == "owner_userbot_trial_confirm")
async def cb_owner_userbot_trial_confirm(callback: CallbackQuery):
    uid = callback.from_user.id
    if ADMIN_ID <= 0 or uid != ADMIN_ID or not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        await callback.answer("Ujian ini untuk owner sahaja.", show_alert=True)
        return
    await callback.answer()
    try:
        slot = await db.get_userbot(uid)
        if not slot:
            try:
                await db.create_userbot(uid)
            except Exception:
                # A concurrent request may have created the unique owner slot.
                logger.warning("Owner trial slot insert not confirmed")
            slot = await db.get_userbot(uid)
        if not slot or slot.get("is_active") is not True or not slot.get("userbot_id"):
            await callback.message.answer("Slot ujian belum disahkan. Tiada syiling ditolak.", reply_markup=kedai_menu_kb())
            return
        await callback.message.answer(
            f"✅ Slot ujian owner tersedia: {slot['userbot_id']}\n"
            "Caj: 0 syiling. Buka Create Userbot untuk pengesahan identiti local.\n"
            "Ini bukan sesi Telegram remote atau akses Auto Promote.",
            parse_mode=None,
            reply_markup=main_menu_kb(),
        )
    except Exception:
        logger.warning("Owner trial slot verification failed")
        await callback.message.answer("Status slot belum disahkan. Tiada syiling ditolak.", reply_markup=kedai_menu_kb())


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
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != callback.from_user.id:
        return
    await _show_userbot_purchase_preview(callback.message, callback.from_user.id)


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

class GiftEntitlementFSM(StatesGroup):
    waiting_target = State()
    waiting_confirmation = State()


@router.message(F.text == "🎁 Gift Userbot")
async def msg_gift_userbot(message: Message, state: FSMContext):
    await state.clear()
    if message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    slot = await db.get_userbot(message.from_user.id)
    if not slot:
        await message.answer("Anda belum mempunyai slot userbot.", reply_markup=kedai_menu_kb())
        return
    await state.set_state(GiftEntitlementFSM.waiting_target)
    await message.answer(
        "🎁 Gift Userbot\n\nPindahkan slot lifetime sahaja, bukan akaun Telegram. "
        "Slot dengan sesi lama atau pelan aktif tidak boleh dipindahkan. "
        "Masukkan Telegram ID penerima yang sudah menggunakan bot. Tiada bayaran.",
        reply_markup=kedai_menu_kb(),
    )


@router.message(GiftEntitlementFSM.waiting_target)
async def process_gift_entitlement_target(message: Message, state: FSMContext):
    if message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or len(raw) > 18 or int(raw) == message.from_user.id or int(raw) == 0:
        await message.answer("Masukkan ID penerima yang sah, bukan ID sendiri.")
        return
    target = int(raw)
    try:
        recipient = await db.get_user_by_id(target)
        slot = await db.get_userbot(message.from_user.id)
        if not recipient or not slot or await db.get_userbot(target):
            await message.answer("Penerima belum berdaftar, sudah mempunyai slot, atau slot anda tidak tersedia.")
            return
        data = f"gift_slot:{target}:{slot['userbot_id']}"
        if len(data.encode("utf-8")) > 64:
            await message.answer("ID slot tidak disokong. Hubungi admin.")
            return
        await state.update_data(target_id=target)
        await state.set_state(GiftEntitlementFSM.waiting_confirmation)
        await message.answer(
            f"Sahkan pemindahan slot {slot['userbot_id']} kepada Telegram ID {target}. "
            "Semak ID dengan penerima. Pemindahan tidak melibatkan sesi, baki atau pelan.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Sahkan Gift Userbot", callback_data=data)],
                [InlineKeyboardButton(text="Batal", callback_data="gift_slot_cancel")],
            ]),
        )
    except Exception as exc:
        logger.error("Gift lookup failed: %s", type(exc).__name__)
        await message.answer("Semakan gagal. Tiada slot dipindahkan.")


@router.callback_query(F.data == "gift_slot_cancel")
async def cancel_gift_entitlement(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.answer("Gift dibatalkan.", reply_markup=kedai_menu_kb())


@router.callback_query(F.data.startswith("gift_slot:"))
async def confirm_gift_entitlement(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    uid = callback.from_user.id
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        return
    try:
        _, target_raw, slot = callback.data.split(":", 2)
        target = int(target_raw)
        data = await state.get_data()
        if await state.get_state() != GiftEntitlementFSM.waiting_confirmation.state or data.get("target_id") != target:
            await callback.message.answer("Pengesahan tamat atau sudah digunakan. Buka Gift Userbot semula.")
            return
        from services.supabase_service import get_client
        client = await get_client()
        result = (await client.rpc("gift_unused_entitlement", {
            "p_from": uid, "p_to": target, "p_slot": slot,
        }).execute()).data or {}
        await state.clear()
        if result.get("success"):
            await callback.message.answer(f"Slot {slot} berjaya dipindahkan kepada ID {target}. Tiada sesi atau baki dipindahkan.", reply_markup=kedai_menu_kb())
        else:
            await callback.message.answer("Gift tidak diluluskan. Slot mungkin mempunyai sesi lama, pelan aktif atau penerima sudah memiliki slot. Tiada perubahan.", reply_markup=kedai_menu_kb())
    except Exception as exc:
        logger.error("Gift confirmation failed: %s", type(exc).__name__)
        await callback.message.answer("Status Gift belum disahkan. Semak Userbot ID sebelum mencuba semula.")


@router.message(GiftUserbotFSM.waiting_target)
async def reject_legacy_gift_input(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Buka Gift Userbot semula untuk pemindahan slot yang selamat.", reply_markup=kedai_menu_kb())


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
