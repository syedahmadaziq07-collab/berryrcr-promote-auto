import logging
from aiogram import Router
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from keyboards import main_menu_kb

router = Router()
logger = logging.getLogger(__name__)

@router.message()
async def fallback_handler(message: Message, state: FSMContext):
    # Never log message bodies: they might contain credentials or personal data.
    text = message.text or ""
    cleaned = text.strip().replace(" ", "")
    if (text.startswith("+") and cleaned[1:].isdigit()) or (cleaned.isdigit() and 4 <= len(cleaned) <= 7):
        await state.clear()
        await message.answer("Jangan kongsi OTP, password atau nombor telefon untuk login. Gunakan menu di bawah.", reply_markup=main_menu_kb())
        return
    current = await state.get_state()
    logger.info("Unhandled message; active_state=%s", bool(current))
    if current:
        await message.answer("Input tidak dikenali. Gunakan /start untuk kembali ke menu atau sambung pesanan melalui Reload Syiling.", reply_markup=main_menu_kb())
    else:
        await message.answer("Sila gunakan menu di bawah.", reply_markup=main_menu_kb())
