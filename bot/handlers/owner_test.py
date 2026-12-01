"""Owner-only sandbox. Never sends real QR, credits real wallet or uses account sessions."""
import logging
import uuid
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from config import ADMIN_ID, COIN_TOPUP_PACKAGES
from services.supabase_service import get_client

router = Router()
logger = logging.getLogger(__name__)

def allowed(user, chat):
    return bool(ADMIN_ID and user and user.id == ADMIN_ID and chat and chat.type == "private" and chat.id == ADMIN_ID)

async def rpc(action, order_id=None, coins=None):
    client = await get_client()
    result = await client.rpc("phase4_test_order", {
        "p_owner_id": ADMIN_ID, "p_action": action,
        "p_order_id": order_id, "p_coins": coins,
    }).execute()
    return result.data

def button(text, action, order_id):
    return [InlineKeyboardButton(text=text, callback_data=f"owner_test:{action}:{order_id}")]

def render(order):
    intro = "OWNER TEST MODE — SIMULASI\nTiada bayaran sebenar. Wallet sebenar tidak berubah.\n\n"
    if not order or order["status"] in {"approved", "cancelled", "rejected"}:
        rows = [[InlineKeyboardButton(text=f'{p["coins"]:,} syiling — RM{p["price_rm"]:g} (TEST)', callback_data=f'owner_test:new:{p["coins"]}')] for p in COIN_TOPUP_PACKAGES]
        if order:
            intro += f'Order terdahulu: {order["order_id"]}\nStatus: {order["status"]}\nBaki simulasi: {order["test_balance"]} syiling\n\n'
        return intro + "Pilih pakej ujian baharu.", InlineKeyboardMarkup(inline_keyboard=rows)
    oid, status = order["order_id"], order["status"]
    lines = intro + f'Order: {oid}\nPakej: {order["coins"]} syiling\nJumlah simulasi: RM{float(order["amount_rm"]):.2f}\nStatus: {status}\n\n'
    if status == "summary":
        rows = [button("Teruskan pembayaran (TEST)", "proceed", oid), button("Batal", "cancel", oid)]
    elif status == "pending":
        lines += "Simulasi halaman QR. Tiada QR bank sebenar."
        rows = [button("Saya sudah bayar (TEST)", "paid", oid), button("Batal", "cancel", oid)]
    elif status == "awaiting_receipt":
        lines += "Gunakan resit dummy melalui butang di bawah. Jangan hantar resit bank sebenar."
        rows = [button("Hantar resit dummy", "receipt", oid), button("Batal", "cancel", oid)]
    elif status == "waiting_approval":
        lines += "Simulasi paparan admin. Pilih keputusan."
        rows = [button("Approve (TEST)", "approve", oid), button("Reject (TEST)", "reject", oid)]
    else:
        rows = []
    return lines, InlineKeyboardMarkup(inline_keyboard=rows)

async def show(message, order):
    body, markup = render(order)
    await message.answer(body, reply_markup=markup)

@router.message(Command("test_mode"))
async def test_mode(message: Message):
    if not allowed(message.from_user, message.chat):
        await message.answer("Mode ujian hanya untuk owner.")
        return
    try:
        await show(message, await rpc("status"))
    except Exception as exc:
        logger.error("Owner test read failed: %s", type(exc).__name__)
        await message.answer("Gagal membaca ujian. Cuba /test_mode semula.")

@router.message(F.text == "💳 Reload Syiling", F.chat.type == "private", F.from_user.id == ADMIN_ID)
async def owner_reload(message: Message):
    if not allowed(message.from_user, message.chat):
        return
    await test_mode(message)

@router.callback_query(F.data.startswith("owner_test:"))
async def owner_test_callback(callback: CallbackQuery):
    chat = getattr(callback.message, "chat", None)
    if not allowed(callback.from_user, chat):
        await callback.answer("Akses ditolak.", show_alert=True)
        return
    await callback.answer()
    try:
        _, action, arg = callback.data.split(":", 2)
        if action == "new":
            order = await rpc("new", "TEST-" + uuid.uuid4().hex[:16], int(arg))
        elif action in {"proceed", "paid", "receipt", "approve", "reject", "cancel"}:
            order = await rpc(action, arg)
        else:
            return
        if order is None:
            await callback.message.answer("Butang lama atau order tidak sah. Gunakan /test_mode.")
            return
        body, markup = render(order)
        try:
            await callback.message.edit_text(body, reply_markup=markup)
        except Exception:
            await callback.message.answer(body, reply_markup=markup)
    except Exception as exc:
        logger.error("Owner test transition failed: %s", type(exc).__name__)
        await callback.message.answer("Status ujian belum disahkan. Gunakan /test_mode untuk sambung.")
