"""Recovery is suspended; a userbot ID is not proof of account ownership."""
from aiogram import Router, F
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from keyboards import main_menu_kb

router = Router()

class LogMasukTokenFSM(StatesGroup):
    waiting_userbot_id = State()

@router.message(F.text == "🔑 Recover Token")
@router.message(LogMasukTokenFSM.waiting_userbot_id)
async def recovery_suspended(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Recover Token ditutup sementara. Jangan kongsi OTP, kata laluan 2FA atau session string. "
        "Hubungi admin untuk semakan pemilikan tanpa memberikan maklumat login Telegram.",
        reply_markup=main_menu_kb(),
    )
