"""Account login and transfer are disabled pending a safe, permission-based design."""
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from keyboards import main_menu_kb, buat_userbot_kb
from services import scheduler_service

router = Router()
ACCOUNT_MAINTENANCE = (
    "Sambungan akaun Telegram ditutup sementara untuk keselamatan. "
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
            await message.answer(
                f'📚 Userbot Anda\nID: {ub["userbot_id"]}\nPelan: {sub["plan"] if sub else "Tiada"}\n'
                "Akaun Telegram: Belum tersedia untuk sambungan.\n\n"
                + ACCOUNT_MAINTENANCE,
                reply_markup=buat_userbot_kb(has_userbot=True, has_plan=bool(sub), has_session=False),
            )
            return
    except Exception:
        await message.answer("Gagal semak status userbot. Cuba lagi.", reply_markup=main_menu_kb())
        return
    await message.answer("Userbot belum dibeli. Semak Shop Zone. Pembelian belum tersedia.", reply_markup=main_menu_kb())

@router.callback_query(F.data.in_({"buat_sambung_akaun", "transfer_userbot_start", "act_plan_select", "activate_plus", "activate_pro", "activate_premium", "confirm_activate_plus", "confirm_activate_pro", "confirm_activate_premium"}))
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
    scheduler_service.stop_promo_job(uid)
    await db.set_promo_running(uid, False)
    await state.clear()
    await callback.message.answer(
        "Penggunaan sesi oleh bot dihentikan. Untuk membatalkan akses Telegram sebenar, "
        "buka Telegram Settings > Devices dan tamatkan sesi yang tidak dikenali atau sesi bot lama.",
        reply_markup=main_menu_kb(),
    )
