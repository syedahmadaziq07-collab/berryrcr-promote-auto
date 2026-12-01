"""
handlers/plan_flow.py — Shared handlers for plan duration selection & purchase confirmation.

Callback patterns:
  plan_dur:{context}:{plan}:{months}   → papar confirmation page
  plan_dur_back:{context}:{plan}       → balik ke duration selection
  plan_final:{context}:{plan}:{months} → proses purchase

Context values:
  "buy" = kedai.py (beli userbot baru + plan)
  "act" = buat_userbot.py (aktifkan plan pada userbot sedia ada)
  "sub" = subscription.py (flow alternatif)
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta

_MY_TZ = timezone(timedelta(hours=8))

from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery

import database as db
from config import COIN_PLANS
from keyboards import (
    plan_duration_kb,
    plan_confirm_final_kb,
    kedai_menu_kb,
    back_to_menu_kb,
)

router = Router()
logger = logging.getLogger(__name__)

PLAN_COINS = {"PLUS": 300, "PRO": 600, "PREMIUM": 1000}
PLAN_ICON  = {"PLUS": "⚡ PLUS", "PRO": "👑 PRO", "PREMIUM": "💎 PREMIUM"}

# ─────────────────────────────────────────────
# In-memory guards
#
# processed_subscription_purchases — idempotency set
#   Key: "{user_id}:{message_id}"
#   Added BEFORE DB write, never removed on success.
#   Prevents duplicate deductions for the same confirm message.
#
# _active_purchases — per-user processing lock
#   Key: user_id (int)
#   Added at start of handler, removed in finally block.
#   Blocks a second tap while the first is still running.
# ─────────────────────────────────────────────
processed_subscription_purchases: set[str] = set()
_active_purchases: set[int] = set()


def _duration_text(plan_key: str) -> str:
    icon            = PLAN_ICON.get(plan_key, plan_key)
    coins_per_month = PLAN_COINS.get(plan_key, 300)
    return (
        f"🗓️ *Pilih Tempoh*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"Plan: *{icon}*\n"
        f"Rate: *{coins_per_month:,} Syiling / bulan*\n\n"
        "Berapa bulan korang nak aktifkan? 👇"
    )


def _confirm_text(plan_key: str, months: int, balance: int) -> str:
    icon            = PLAN_ICON.get(plan_key, plan_key)
    coins_per_month = PLAN_COINS.get(plan_key, 300)
    total           = coins_per_month * months
    after           = balance - total
    return (
        f"📋 *Confirm Purchase*\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"📦 Plan Selected:\n*{icon}*\n\n"
        f"🗓️ Duration:\n*{months} bulan*\n\n"
        f"🪙 Total:\n*{total:,} Syiling*\n\n"
        "━━━━━━━━━━━━━━━\n"
        f"💰 Wallet:\n*{balance:,} Syiling*\n\n"
        f"📌 Baki selepas tempahan:\n*{balance:,} Syiling*\n\nTempahan percuma sahaja. Tiada potongan baki atau tempoh aktif. Servis belum tersedia."
    )


# ─────────────────────────────────────────────
# Langkah 1 → Langkah 2: Papar confirmation
# ─────────────────────────────────────────────

@router.callback_query(F.data.startswith("plan_dur:"))
async def cb_plan_dur(callback: CallbackQuery):
    await callback.answer()
    try:
        _, context, plan_key, months_str = callback.data.split(":")
        months   = int(months_str)
        plan_key = plan_key.upper()
    except Exception:
        await callback.answer("⚠️ Ralat data.", show_alert=True)
        return

    if plan_key not in PLAN_COINS or months not in range(1, 13):
        await callback.answer("⚠️ Pelan tidak sah.", show_alert=True)
        return

    uid     = callback.from_user.id
    balance = await db.get_wallet(uid)
    total   = PLAN_COINS[plan_key] * months
    text    = _confirm_text(plan_key, months, balance)

    if balance < total:
        text += "\n\nTidak perlu reload untuk tempahan percuma."

    await callback.message.edit_text(
        text, parse_mode="Markdown",
        reply_markup=plan_confirm_final_kb(context, plan_key, months),
    )


# ─────────────────────────────────────────────
# Back dari confirmation → balik ke duration
# ─────────────────────────────────────────────

@router.callback_query(F.data.startswith("plan_dur_back:"))
async def cb_plan_dur_back(callback: CallbackQuery):
    await callback.answer()
    try:
        _, context, plan_key = callback.data.split(":")
        plan_key = plan_key.upper()
    except Exception:
        await callback.answer("⚠️ Ralat.", show_alert=True)
        return

    await callback.message.edit_text(
        _duration_text(plan_key),
        parse_mode="Markdown",
        reply_markup=plan_duration_kb(plan_key, context),
    )


# ─────────────────────────────────────────────
# Langkah 2 → Proses purchase (idempotent)
# ─────────────────────────────────────────────

@router.callback_query(F.data.startswith("plan_final:"))
async def cb_plan_final(callback: CallbackQuery):
    # Do not charge for time-based service until the connection and delivery are ready.
    await callback.answer("Pembelian dan renewal belum tersedia. Baki tidak ditolak.", show_alert=True)


@router.callback_query(F.data.startswith("reserve_plan:"))
async def reserve_plan(callback: CallbackQuery):
    await callback.answer()
    user = callback.from_user
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != user.id:
        return
    try:
        _, context, plan, raw = callback.data.split(":")
        months = int(raw)
        if context not in {"buy", "act", "sub", "renew"} or plan not in PLAN_COINS or not 1 <= months <= 12:
            raise ValueError()
        await db.ensure_user(user.id, user.username or "", user.full_name or "")
        cost = await db.reserve_service(user.id, "plan", plan, months)
        await callback.message.answer(f"Tempahan {plan} ({months} bulan) direkodkan. Harga asal: {cost:,} Syiling. Tiada debit atau perubahan expiry. Pelan belum aktif.", reply_markup=kedai_menu_kb())
    except Exception as exc:
        logger.error("Plan reservation failed: %s", type(exc).__name__)
        await callback.message.answer("Tempahan belum disahkan. Cuba semula; tiada baki ditolak.")
