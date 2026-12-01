import logging
import re
from aiogram import Router, F
from aiogram.types import (
    CallbackQuery, Message,
    InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from keyboards import back_to_menu_kb
from services.email_service import send_confirmation_email

router = Router()
logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[\w.+-]+@[\w-]+\.[a-zA-Z]{2,}$")


class SettingsExtraFSM(StatesGroup):
    waiting_email = State()


# ─────────────────────────────────────────────
# 🔕 URUS PEMBERITAHUAN
# ─────────────────────────────────────────────

@router.callback_query(F.data == "notif_menu")
async def cb_notif_menu(callback: CallbackQuery):
    await callback.answer()
    uid    = callback.from_user.id
    aktif  = await db.get_notif_status(uid)
    icon   = "🔔 On" if aktif else "🔕 Off"

    await callback.message.edit_text(
        "🔔 *Notification*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Current status: *{icon}*\n\n"
        "You'll get notified every time your promo message gets sent.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔔 Turn On",  callback_data="notif_on"),
                InlineKeyboardButton(text="🔕 Turn Off", callback_data="notif_off"),
            ],
            [InlineKeyboardButton(text="⬅️ Back", callback_data="main_menu")],
        ]),
    )


@router.callback_query(F.data == "notif_on")
async def cb_notif_on(callback: CallbackQuery):
    await callback.answer()
    uid = callback.from_user.id
    await db.set_notif_status(uid, True)
    await callback.message.edit_text(
        "🔔 *Notification*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Current status: *🔔 On*\n\n"
        "Notification ON — you'll get pinged each time a promo goes out.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔔 Turn On",  callback_data="notif_on"),
                InlineKeyboardButton(text="🔕 Turn Off", callback_data="notif_off"),
            ],
            [InlineKeyboardButton(text="⬅️ Back", callback_data="main_menu")],
        ]),
    )


@router.callback_query(F.data == "notif_off")
async def cb_notif_off(callback: CallbackQuery):
    await callback.answer()
    uid = callback.from_user.id
    await db.set_notif_status(uid, False)
    await callback.message.edit_text(
        "🔕 *Notification*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Current status: *🔕 Off*\n\n"
        "Notification OFF — no more pings for you.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔔 Turn On",  callback_data="notif_on"),
                InlineKeyboardButton(text="🔕 Turn Off", callback_data="notif_off"),
            ],
            [InlineKeyboardButton(text="⬅️ Back", callback_data="main_menu")],
        ]),
    )


# ─────────────────────────────────────────────
# 📧 EMEL SANDARAN
# ─────────────────────────────────────────────

@router.callback_query(F.data.in_({"email_menu", "email_set"}))
async def cb_email_suspended(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer("Backup Email belum tersedia.", show_alert=True)
    await callback.message.answer("Backup Email ditutup sehingga pengesahan pemilikan email tersedia. Jangan kongsi kod login.")

@router.message(SettingsExtraFSM.waiting_email)
async def process_email(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Backup Email belum tersedia. Email yang dihantar tidak digunakan untuk recovery.")
