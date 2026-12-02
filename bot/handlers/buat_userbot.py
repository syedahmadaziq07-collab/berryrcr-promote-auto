"""Account login and transfer are disabled pending a safe, permission-based design."""
import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from services.supabase_service import get_client
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from keyboards import main_menu_kb, buat_userbot_kb
from services import scheduler_service

router = Router()
ACCOUNT_MAINTENANCE = (
    "Pengesahan identiti melalui client local tersedia. Akses akaun dari server dan auto-promote belum tersedia. "
    "Jangan hantar nombor OTP, kata laluan 2FA atau session string kepada bot atau admin."
)

class BuatUserbotFSM(StatesGroup):
    waiting_phone = State()
    waiting_otp = State()
    waiting_2fa = State()

class TransferUserbotFSM(StatesGroup):
    waiting_target = State()

async def _show_account_status(message, uid: int):
    try:
        ub = await db.get_userbot(uid)
        sub = await db.get_active_subscription(uid)
        client = await get_client()
        result = await client.table("local_client_verification").select("verified_at").eq("user_id", uid).limit(1).execute()
        verified = bool(result.data and result.data[0].get("verified_at"))
        rows = [[InlineKeyboardButton(text="Sahkan identiti Telegram", callback_data="buat_sambung_akaun")]]
        if verified:
            rows = [[InlineKeyboardButton(text="Padam pengesahan identiti", callback_data="disconnect_account")]]
        rows.append([InlineKeyboardButton(text="Panduan sesi Telegram local (PC)", url="https://github.com/syedahmadaziq07-collab/berryrcr-promote-auto/tree/main/diagnostics#persistent-local-session-experimental")])
        rows.append([InlineKeyboardButton(text="Kembali", callback_data="main_menu")])
        await message.answer(
            "📚 Create Userbot\n"
            f"ID Telegram: {uid}\n"
            f"Slot Userbot: {ub['userbot_id'] if ub else 'Belum dibeli'}\n"
            f"Pelan: {sub['plan'] if sub else 'Tiada'}\n"
            f"Identiti Telegram: {'Disahkan' if verified else 'Belum disahkan'}\n"
            "Sesi remote: Tidak disambungkan\n"
            "Auto Promote: Belum tersedia\n\n"
            "Pengesahan identiti percuma tidak memberikan bot akses kepada akaun peribadi anda.",
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
    except Exception:
        await message.answer("Status pengesahan belum dapat disemak. Cuba lagi.", reply_markup=main_menu_kb())


@router.message(F.text == "📚 Create Userbot")
async def msg_buat_userbot(message: Message, state: FSMContext):
    if not message.from_user or message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    await state.clear()
    await _show_account_status(message, message.from_user.id)


@router.callback_query(F.data.in_({"transfer_userbot_start", "act_plan_select", "activate_plus", "activate_pro", "activate_premium", "confirm_activate_plus", "confirm_activate_pro", "confirm_activate_premium"}))
async def cb_account_suspended(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer("Fungsi ditutup sementara.", show_alert=True)
    await callback.message.answer(ACCOUNT_MAINTENANCE, reply_markup=main_menu_kb())

@router.message(BuatUserbotFSM.waiting_phone)
@router.message(BuatUserbotFSM.waiting_otp)
@router.message(BuatUserbotFSM.waiting_2fa)
@router.message(TransferUserbotFSM.waiting_target)
async def reject_legacy_account_input(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(ACCOUNT_MAINTENANCE, reply_markup=main_menu_kb())

@router.callback_query(F.data == "disconnect_account")
async def cb_disconnect(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    uid = callback.from_user.id
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        return
    client = await get_client()
    await client.table("local_client_verification").delete().eq("user_id",uid).execute()
    scheduler_service.stop_promo_job(uid)
    await db.set_promo_running(uid, False)
    await state.clear()
    await callback.message.answer(
        "Rekod pengesahan identiti dipadam dan promosi dihentikan. Untuk membatalkan sesi Telegram sebenar, "
        "buka Telegram Settings > Devices dan tamatkan sesi yang tidak dikenali atau sesi bot lama.",
        reply_markup=main_menu_kb(),
    )


@router.callback_query(F.data == "buat_sambung_akaun")
async def start_local_pairing(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        await callback.answer("Gunakan chat peribadi bot.", show_alert=True)
        return
    await callback.answer()
    await state.clear()
    try:
        client = await get_client()
        code = secrets.token_hex(16)
        now = datetime.now(timezone.utc)
        await client.table("local_client_verification").upsert({
            "user_id": uid,
            "challenge_hash": hashlib.sha256(code.encode()).hexdigest(),
            "expires_at": (now + timedelta(minutes=10)).isoformat(),
            "verified_at": None,
            "updated_at": now.isoformat(),
        }, on_conflict="user_id").execute()
        await callback.message.answer(
            f"Sahkan identiti Telegram ID {uid}?\n\n"
            "Tekan Sahkan untuk merekod persetujuan dan identiti akaun Telegram "
            "yang sedang menggunakan chat ini. Percuma; tiada sesi remote atau akses mesej peribadi. "
            "Jangan masukkan OTP atau password 2FA.",
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Sahkan identiti", callback_data="identity_confirm:" + code)],
                [InlineKeyboardButton(text="Batal", callback_data="main_menu")],
            ]),
        )
    except Exception:
        await callback.message.answer("Pengesahan tidak dapat dimulakan. Tekan /start dahulu dan cuba lagi.")


@router.callback_query(F.data.startswith("identity_confirm:"))
async def confirm_telegram_identity(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        await callback.answer("Gunakan chat peribadi bot.", show_alert=True)
        return
    code = callback.data.split(":", 1)[1]
    if len(code) != 32 or any(ch not in "0123456789abcdef" for ch in code):
        await callback.answer("Pengesahan tidak sah.", show_alert=True)
        return
    await callback.answer()
    try:
        client = await get_client()
        now = datetime.now(timezone.utc).isoformat()
        result = await client.table("local_client_verification").update({
            "challenge_hash": None, "expires_at": None, "verified_at": now, "updated_at": now,
        }).eq("user_id", uid).eq("challenge_hash", hashlib.sha256(code.encode()).hexdigest()).gt("expires_at", now).execute()
        if not result.data or not any(row.get("verified_at") for row in result.data):
            await callback.message.answer("Pengesahan tamat, sudah digunakan atau belum disahkan. Buka Create Userbot semula.")
            return
        await state.clear()
        await callback.message.answer("✅ Identiti Telegram disahkan. Sesi Userbot masih tidak disambungkan.")
        await _show_account_status(callback.message, uid)
    except Exception:
        await callback.message.answer("Pengesahan belum disahkan. Cuba semak Create Userbot.")


@router.message(Command("link_confirm"))
async def confirm_local_pairing(message: Message, command: CommandObject):
    uid = message.from_user.id
    if message.chat.type != "private" or message.chat.id != uid:
        return
    code = (command.args or "").strip().lower()
    if len(code) != 32 or any(c not in "0123456789abcdef" for c in code):
        await message.answer("Kod pairing tidak sah. Jangan masukkan OTP Telegram di sini.")
        return
    try:
        client = await get_client()
        result = await client.rpc("confirm_local_client", {
            "p_user_id": uid, "p_challenge_hash": hashlib.sha256(code.encode()).hexdigest(),
        }).execute()
        if result.data is not True:
            await message.answer("Kod pairing salah, tamat tempoh atau sudah digunakan.")
            return
        await message.answer("✅ Identiti Telegram disahkan. Ini bukan sesi remote aktif; auto-promote masih belum tersedia.", reply_markup=main_menu_kb())
    except Exception:
        await message.answer("Pengesahan belum disahkan. Semak semula melalui Create Userbot.")
