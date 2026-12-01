"""Account login and transfer are disabled pending a safe, permission-based design."""
import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from services.supabase_service import get_client
from aiogram.types import Message, CallbackQuery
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

@router.message(F.text == "📚 Create Userbot")
async def msg_buat_userbot(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    try:
        ub = await db.get_userbot(uid)
        sub = await db.get_active_subscription(uid)
        if ub:
            client = await get_client()
            result = await client.table("local_client_verification").select("verified_at").eq("user_id", uid).limit(1).execute()
            verified = bool(result.data and result.data[0].get("verified_at"))
            await message.answer(
                f'📚 Userbot Anda\nID: {ub["userbot_id"]}\nPelan: {sub["plan"] if sub else "Tiada"}\n'
                f"Identiti Telegram: {'Disahkan' if verified else 'Belum disahkan'}\n"
                "Sesi remote: Tidak disambungkan.\n\n"
                + ACCOUNT_MAINTENANCE,
                reply_markup=buat_userbot_kb(has_userbot=True, has_plan=bool(sub), has_session=False, identity_verified=verified),
            )
            return
    except Exception:
        await message.answer("Gagal semak status userbot. Cuba lagi.", reply_markup=main_menu_kb())
        return
    await message.answer("Userbot belum dibeli. Semak Shop Zone. Pembelian belum tersedia.", reply_markup=main_menu_kb())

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
    await callback.answer()
    uid = callback.from_user.id
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != uid:
        return
    await state.clear()
    try:
        slot = await db.get_userbot(uid)
        if not slot or slot.get("is_active") is not True:
            await callback.message.answer("Slot Userbot aktif diperlukan.")
            return
        code = secrets.token_hex(16)
        client = await get_client()
        await client.table("local_client_verification").upsert({
            "user_id": uid, "challenge_hash": hashlib.sha256(code.encode()).hexdigest(),
            "expires_at": (datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
            "verified_at": None, "updated_at": datetime.now(timezone.utc).isoformat(),
        }, on_conflict="user_id").execute()
        await callback.message.answer(
            "📱 Sambung Akaun — pengesahan identiti local\n\n"
            "1. Pada komputer sendiri, baca panduan: "
            "https://github.com/syedahmadaziq07-collab/berryrcr-promote-auto/tree/main/diagnostics\n"
            "2. Jalankan modul OTP local dan pilih pairing.\n"
            f"3. Masukkan ID Telegram anda: {uid}\n"
            f"4. Masukkan kod pairing: {code}\n\n"
            "Kod pairing sah 10 minit dan bukan OTP Telegram. "
            "OTP dan 2FA hanya dimasukkan pada komputer sendiri. "
            "Ini mengesahkan identiti sahaja; tiada sesi server atau auto-promote diaktifkan."
        )
    except Exception:
        await callback.message.answer("Pairing gagal dimulakan. Cuba lagi. Jangan hantar OTP atau kata laluan.")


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
