"""Opt-in, one-time owned-channel scheduling UI. Legacy promotion stays disabled."""
import os
from datetime import datetime, timezone
from uuid import uuid4, UUID

from aiogram import Router, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from config import ADMIN_ID
from keyboards import back_to_menu_kb
from services.supabase_service import get_client
from services.approved_channel_post import ApprovedPost, approve, verify_channel_owner
from services.approved_channel_store import ApprovedChannelStore
from services.approved_channel_preview import MYT, parse_myt, make_preview, confirm_preview

router = Router()

class ApprovedChannelFSM(StatesGroup):
    choose_time = State()
    confirm = State()

def private(message, uid):
    return bool(message and message.chat.type == "private" and message.chat.id == uid)

def enabled(uid):
    if os.getenv("APPROVED_CHANNEL_UI_ENABLED", "") != "true":
        return False
    # Owner-only testing until the scheduler is explicitly enabled.
    return uid == ADMIN_ID or os.getenv("APPROVED_CHANNEL_WORKER_ENABLED", "") == "true"

def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=value) for label, value in row]
        for row in rows
    ])

async def draft(uid):
    settings = await db.get_promo_settings(uid) or {}
    return settings.get("message") or ""

async def show_menu(message, uid, state):
    if not private(message, uid):
        return
    await state.clear()
    if not enabled(uid):
        await message.answer("Jadual channel belum dibuka. Tiada bayaran atau penghantaran automatik.", reply_markup=back_to_menu_kb())
        return
    try:
        client = await get_client()
        result = await client.table("approved_channel_posts").select("id,channel_id,scheduled_at,state").eq("owner_id", uid).order("created_at", desc=True).limit(1).execute()
        if result.data:
            job = result.data[0]
            if job["state"] in ("pending", "claimed"):
                when = datetime.fromisoformat(job["scheduled_at"]).astimezone(MYT)
                buttons = [[("Batal jadual", "ap_cancel_job:" + UUID(job["id"]).hex)]] if job["state"] == "pending" else []
                buttons.append([("Kembali", "main_menu")])
                await message.answer(f"Jadual sedia ada\nChannel: {job['channel_id']}\nMasa: {when:%d/%m/%Y %H:%M} MYT\nStatus: {job['state']}\nBelum disahkan dihantar.", parse_mode=None, reply_markup=kb(*buttons))
                return
        groups = await db.get_selected_groups(uid)
        buttons = []
        for row in groups:
            try:
                channel = int(row["group_id"])
                if channel >= 0:
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            label = str(row.get("group_name") or row.get("group_title") or channel)[:45]
            buttons.append([(label, f"ap_channel:{channel}")])
            if len(buttons) == 20:
                break
        buttons += [[("Manage Group", "groups_manage")], [("Edit Message", "set_message")], [("Kembali", "main_menu")]]
        await message.answer("Jadual pengumuman sekali hantar. Pilih channel milik anda sendiri. Bot mesti admin dengan izin post. Gunakan draf Edit Message. Tiada posting berulang.", parse_mode=None, reply_markup=kb(*buttons))
    except Exception:
        await message.answer("Jadual belum dapat dimuat. Cuba lagi.")

@router.message(F.text == "🚀 Mula Promote")
async def msg_start_promote(message: Message, state: FSMContext):
    await show_menu(message, message.from_user.id, state)

@router.callback_query(F.data == "start_promote")
async def cb_start_promote(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await show_menu(callback.message, callback.from_user.id, state)

@router.callback_query(F.data.startswith("ap_channel:"))
async def choose_channel(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if not private(callback.message, uid) or not enabled(uid):
        await callback.answer("Tidak tersedia.", show_alert=True)
        return
    await callback.answer()
    await state.clear()
    try:
        channel = int(callback.data.split(":", 1)[1])
        saved = await db.get_selected_groups(uid)
        if channel >= 0 or not any(str(row.get("group_id")) == str(channel) for row in saved):
            raise PermissionError()
        text = await draft(uid)
        if not text.strip():
            await callback.message.answer("Simpan draf menggunakan Edit Message dahulu.", reply_markup=kb([("Edit Message", "set_message")]))
            return
        await verify_channel_owner(callback.bot, ApprovedPost(uid, channel, text, datetime.now(timezone.utc)))
        await state.set_data({"approved_channel_id": channel})
        await state.set_state(ApprovedChannelFSM.choose_time)
        await callback.message.answer("Masukkan tarikh dan masa Malaysia (YYYY-MM-DD HH:MM), 10 minit hingga 30 hari akan datang. Contoh: 2026-12-03 20:00.", reply_markup=kb([("Batal", "ap_cancel_preview")]))
    except Exception:
        await callback.message.answer("Channel mesti milik anda dan bot mesti mempunyai izin post.")

@router.message(ApprovedChannelFSM.choose_time, F.text)
async def choose_time(message: Message, state: FSMContext):
    uid = message.from_user.id
    if not private(message, uid) or not enabled(uid):
        return
    try:
        now = datetime.now(timezone.utc)
        scheduled = parse_myt(message.text.strip(), now)
        data = await state.get_data()
        channel = int(data["approved_channel_id"])
        text = await draft(uid)
        nonce = uuid4().hex
        preview = make_preview(uid, channel, text, scheduled, nonce, now)
        await verify_channel_owner(message.bot, ApprovedPost(uid, channel, text, scheduled))
        chat = await message.bot.get_chat(channel)
        await state.set_data(preview)
        await state.set_state(ApprovedChannelFSM.confirm)
        await message.answer(f"Semak pengumuman sekali hantar\nChannel: {chat.title or channel}\nID: {channel}\nMasa: {scheduled:%d/%m/%Y %H:%M} MYT\nMesej penuh di bawah. Tekan Sahkan hanya jika bersetuju.", parse_mode=None)
        await message.answer(text, parse_mode=None, reply_markup=kb([("✅ Sahkan jadual", "ap_confirm:" + nonce)], [("Batal", "ap_cancel_preview")]))
    except Exception:
        await message.answer("Masa, draf atau izin tidak sah. Pilih masa sekurang-kurangnya 10 minit ke hadapan dan draf yang muat dalam preview.", reply_markup=kb([("Batal", "ap_cancel_preview")]))

@router.callback_query(F.data.startswith("ap_confirm:"))
async def confirm(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if not private(callback.message, uid) or not enabled(uid):
        await callback.answer("Tidak tersedia.", show_alert=True)
        return
    await callback.answer()
    try:
        if await state.get_state() != ApprovedChannelFSM.confirm.state:
            raise ValueError("Expired preview")
        nonce = callback.data.split(":", 1)[1]
        post = confirm_preview(await state.get_data(), uid, nonce, await draft(uid), datetime.now(timezone.utc))
        saved = await db.get_selected_groups(uid)
        if not any(str(row.get("group_id")) == str(post.channel_id) for row in saved):
            raise PermissionError()
        if callback.message.text != post.text:
            raise ValueError("Displayed preview differs")
        store = ApprovedChannelStore(await get_client(), confirmation_id=nonce)
        job_id = await approve(callback.bot, store, post, confirmed=True)
        await state.clear()
        await callback.message.answer("Jadual disimpan sebagai pending, bukan dihantar. " + ("Worker belum diaktifkan; ujian owner sahaja." if os.getenv("APPROVED_CHANNEL_WORKER_ENABLED", "") != "true" else "Semak status melalui Start Promote."), reply_markup=kb([("Batal jadual", "ap_cancel_job:" + UUID(job_id).hex)], [("Kembali", "main_menu")]))
    except Exception:
        await callback.message.answer("Jadual tidak dapat disahkan. Draf mungkin berubah, preview tamat, atau sudah ada jadual. Semak Start Promote sebelum mencuba semula.")

@router.callback_query(F.data == "ap_cancel_preview")
async def cancel_preview(callback: CallbackQuery, state: FSMContext):
    if not private(callback.message, callback.from_user.id):
        await callback.answer("Tidak tersedia.", show_alert=True)
        return
    await state.clear()
    await callback.answer("Preview dibatalkan")
    await callback.message.answer("Preview dibatalkan. Tiada jadual baharu.", reply_markup=back_to_menu_kb())

@router.callback_query(F.data.startswith("ap_cancel_job:"))
async def cancel_job(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    if not private(callback.message, uid):
        await callback.answer("Tidak tersedia.", show_alert=True)
        return
    await callback.answer()
    try:
        store = ApprovedChannelStore(await get_client())
        cancelled = await store.cancel(uid, callback.data.split(":", 1)[1])
        await state.clear()
        await callback.message.answer("Jadual dibatalkan." if cancelled else "Jadual tidak lagi pending atau bukan milik anda.", reply_markup=back_to_menu_kb())
    except Exception:
        await callback.message.answer("Pembatalan belum disahkan. Cuba semak status.")

async def stop_legacy(message, uid, state):
    if not private(message, uid):
        return
    await state.clear()
    try:
        await db.set_promo_running(uid, False)
        await message.answer("Promosi legacy dihentikan. Untuk membatalkan pengumuman berjadual, buka Start Promote dan pilih Batal jadual.", reply_markup=kb([("Semak jadual", "start_promote")]))
    except Exception:
        await message.answer("Status henti belum disahkan.")

@router.message(F.text == "⏹️ Henti Promote")
async def msg_stop_promote(message: Message, state: FSMContext):
    await stop_legacy(message, message.from_user.id, state)

@router.callback_query(F.data == "stop_promote")
async def cb_stop_promote(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await stop_legacy(callback.message, callback.from_user.id, state)
