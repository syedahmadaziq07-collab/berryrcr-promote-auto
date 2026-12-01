import logging
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import database as db
from keyboards import back_to_menu_kb, groups_selection_kb

router = Router()
logger = logging.getLogger(__name__)


class GroupsFSM(StatesGroup):
    selecting    = State()
    adding_manual = State()


_temp_groups: dict = {}
_temp_selected: dict = {}


def _groups_manage_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👁️ Lihat Kumpulan",   callback_data="view_groups"),
            InlineKeyboardButton(text="➕ Tambah Kumpulan",  callback_data="add_group_manual"),
        ],
        [
            InlineKeyboardButton(text="✂️ Buang Kumpulan",   callback_data="remove_group_menu"),
            InlineKeyboardButton(text="🧹 Kosongkan Semua",  callback_data="clear_groups_confirm"),
        ],
        [
            InlineKeyboardButton(text="🔄 Pilih dari Senarai", callback_data="select_groups_list"),
        ],
        [InlineKeyboardButton(text="🔙 Kembali", callback_data="main_menu")],
    ])


def _remove_group_list_kb(groups: list) -> InlineKeyboardMarkup:
    buttons = []
    for g in groups:
        title = (g.get("group_name") or g.get("group_title") or "Tanpa nama")[:28]
        buttons.append([
            InlineKeyboardButton(
                text=f"✂️ {title}",
                callback_data=f"rm_grp_{g['group_id']}",
            )
        ])
    buttons.append([InlineKeyboardButton(text="🔙 Kembali", callback_data="groups_manage")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _confirm_remove_kb(group_id: str, group_title: str) -> InlineKeyboardMarkup:
    safe_title = group_title[:20]
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Ya, Buang",  callback_data=f"rm_grp_confirm_{group_id}"),
            InlineKeyboardButton(text="❌ Batal",       callback_data="remove_group_menu"),
        ]
    ])


def _confirm_clear_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Ya, Kosongkan Semua", callback_data="clear_groups_do"),
            InlineKeyboardButton(text="❌ Batal",                callback_data="groups_manage"),
        ]
    ])


# ─────────────────────────────────────────────
# Entry: Menu Urus Kumpulan
# ─────────────────────────────────────────────

@router.callback_query(F.data == "groups_manage")
async def cb_groups_manage(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    uid    = callback.from_user.id
    groups = await db.get_selected_groups(uid)
    await callback.message.edit_text(
        f"👥 *Urus Kumpulan*\n\n"
        f"Kumpulan dipilih: *{len(groups)} kumpulan*\n\n"
        "Pilih tindakan:",
        parse_mode="Markdown",
        reply_markup=_groups_manage_kb(),
    )


# ─────────────────────────────────────────────
# 👁️ Lihat Kumpulan
# ─────────────────────────────────────────────

@router.callback_query(F.data == "view_groups")
async def cb_view_groups(callback: CallbackQuery):
    await callback.answer()
    uid    = callback.from_user.id
    groups = await db.get_selected_groups(uid)

    if not groups:
        await callback.message.edit_text(
            "👁️ *SENARAI KUMPULAN AKTIF*\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "_Tiada kumpulan dipilih._\n"
            "━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown",
            reply_markup=_groups_manage_kb(),
        )
        return

    lines = []
    for i, g in enumerate(groups, 1):
        title = g.get("group_name") or g.get("group_title") or "Tanpa nama"
        lines.append(f"{i}. {title}")

    text = (
        "👁️ *SENARAI KUMPULAN AKTIF*\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        + "\n".join(lines) + "\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Jumlah: *{len(groups)} kumpulan dipilih*"
    )
    await callback.message.edit_text(
        text, parse_mode="Markdown", reply_markup=_groups_manage_kb()
    )


# ─────────────────────────────────────────────
# ➕ Tambah Kumpulan Secara Manual
# ─────────────────────────────────────────────

@router.callback_query(F.data == "add_group_manual")
async def cb_add_group_manual(callback: CallbackQuery, state: FSMContext):
    if not callback.message or callback.message.chat.type != "private" or callback.message.chat.id != callback.from_user.id:
        await callback.answer("Gunakan chat peribadi bot.", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_text(
        "Tambah Kumpulan Manual\n\n"
        "1. Pastikan anda admin atau pemilik group/channel.\n"
        "2. Tambah bot ini sebagai admin dengan izin yang sesuai.\n"
        "3. Hantar ID group/channel (nombor negatif) atau @username.\n\n"
        "Ini hanya menyimpan destinasi yang dibenarkan. Auto Promote belum tersedia.",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Batal", callback_data="groups_manage")]
        ]),
    )
    await state.set_state(GroupsFSM.adding_manual)


@router.message(GroupsFSM.adding_manual)
async def process_add_group_manual(message: Message, state: FSMContext):
    await state.clear()
    if not message.from_user or message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    uid = message.from_user.id
    raw = (message.text or "").strip()
    if raw.startswith("@") and raw[1:].isascii() and raw[1:].replace("_", "").isalnum() and 5 <= len(raw[1:]) <= 32:
        target = raw
    elif raw.startswith("-") and raw[1:].isascii() and raw[1:].isdigit() and 1 <= len(raw[1:]) <= 16 and int(raw) < 0:
        target = int(raw)
    else:
        await message.answer("ID atau username tidak sah.", reply_markup=back_to_menu_kb())
        return
    try:
        chat = await message.bot.get_chat(target)
        if chat.type not in ("group", "supergroup", "channel"):
            await message.answer("Destinasi mestilah group atau channel.", reply_markup=back_to_menu_kb())
            return
        bot_member = await message.bot.get_chat_member(chat.id, message.bot.id)
        user_member = await message.bot.get_chat_member(chat.id, uid)
        if bot_member.status != "administrator" or user_member.status not in ("creator", "administrator"):
            await message.answer("Anda dan bot mesti mempunyai akses admin yang sah.", reply_markup=back_to_menu_kb())
            return
        if chat.type == "channel" and not getattr(bot_member, "can_post_messages", False):
            await message.answer("Bot belum diberi kebenaran post pada channel.", reply_markup=back_to_menu_kb())
            return
        gid = str(chat.id)
        saved = await db.get_selected_groups(uid)
        if any(str(row.get("group_id")) == gid for row in saved):
            await message.answer("Destinasi sudah ada dalam senarai.", reply_markup=back_to_menu_kb())
            return
        added = await db.add_single_group(uid, gid, chat.title or "", chat.username, target_type=chat.type)
        if not added:
            await message.answer("Destinasi belum berjaya disimpan. Cuba lagi.", reply_markup=back_to_menu_kb())
            return
        await message.answer(
            f"✅ Destinasi disimpan: {chat.title or gid}\nAuto Promote belum tersedia.",
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="👥 Urus Kumpulan", callback_data="groups_manage")]
            ]),
        )
    except Exception:
        logger.warning("Bot API destination verification failed uid=%s", uid)
        await message.answer("Gagal mengesahkan destinasi. Semak ID dan akses admin bot.", reply_markup=back_to_menu_kb())


# ─────────────────────────────────────────────
# ✂️ Buang Kumpulan (dengan pengesahan)
# ─────────────────────────────────────────────

@router.callback_query(F.data == "remove_group_menu")
async def cb_remove_group_menu(callback: CallbackQuery):
    await callback.answer()
    uid    = callback.from_user.id
    groups = await db.get_selected_groups(uid)

    if not groups:
        await callback.message.edit_text(
            "✂️ *Buang Kumpulan*\n\nTiada kumpulan untuk dibuang.",
            parse_mode="Markdown",
            reply_markup=_groups_manage_kb(),
        )
        return

    await callback.message.edit_text(
        "✂️ *Buang Kumpulan*\n\nPilih kumpulan yang ingin dibuang:",
        parse_mode="Markdown",
        reply_markup=_remove_group_list_kb(groups),
    )


@router.callback_query(F.data.startswith("rm_grp_") & ~F.data.startswith("rm_grp_confirm_"))
async def cb_rm_grp_ask(callback: CallbackQuery):
    await callback.answer()
    uid      = callback.from_user.id
    group_id = callback.data.replace("rm_grp_", "")
    groups   = await db.get_selected_groups(uid)
    group    = next((g for g in groups if g["group_id"] == group_id), None)

    if not group:
        await callback.answer("⚠️ Kumpulan tidak dijumpai.", show_alert=True)
        return

    title = group.get("group_name") or group.get("group_title") or "Tanpa nama"
    await callback.message.edit_text(
        f"✂️ *Buang Kumpulan?*\n\n"
        f"Adakah anda pasti mahu membuang:\n"
        f"📍 *{title}*",
        parse_mode="Markdown",
        reply_markup=_confirm_remove_kb(group_id, title),
    )


@router.callback_query(F.data.startswith("rm_grp_confirm_"))
async def cb_rm_grp_confirm(callback: CallbackQuery):
    await callback.answer()
    uid      = callback.from_user.id
    group_id = callback.data.replace("rm_grp_confirm_", "")

    ok = await db.remove_single_group(uid, group_id)
    if ok:
        groups = await db.get_selected_groups(uid)
        await callback.message.edit_text(
            f"✅ *Kumpulan berjaya dibuang.*\n\n"
            f"Baki kumpulan: *{len(groups)} kumpulan*",
            parse_mode="Markdown",
            reply_markup=_groups_manage_kb(),
        )
    else:
        await callback.message.edit_text(
            "❌ Gagal membuang kumpulan. Sila cuba lagi.",
            reply_markup=_groups_manage_kb(),
        )


# ─────────────────────────────────────────────
# 🧹 Kosongkan Semua Kumpulan
# ─────────────────────────────────────────────

@router.callback_query(F.data == "clear_groups_confirm")
async def cb_clear_groups_confirm(callback: CallbackQuery):
    await callback.answer()
    await callback.message.edit_text(
        "🧹 *Kosongkan Semua Kumpulan?*\n\n"
        "Adakah anda pasti mahu memadamkan *SEMUA* kumpulan dari senarai promote?",
        parse_mode="Markdown",
        reply_markup=_confirm_clear_kb(),
    )


@router.callback_query(F.data == "clear_groups_do")
async def cb_clear_groups_do(callback: CallbackQuery):
    await callback.answer()
    uid   = callback.from_user.id
    count = await db.clear_all_groups(uid)
    await callback.message.edit_text(
        f"✅ *{count} kumpulan telah dipadamkan.*\n\n"
        "Senarai kumpulan kini kosong.",
        parse_mode="Markdown",
        reply_markup=_groups_manage_kb(),
    )


# ─────────────────────────────────────────────
# 🔄 Pilih dari Senarai Kumpulan (existing flow)
# ─────────────────────────────────────────────

@router.callback_query(F.data.in_({"select_groups_list", "select_groups"}))
async def cb_select_groups_list(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        "Bot tidak membaca senarai group akaun peribadi. "
        "Gunakan Tambah Kumpulan untuk mengesahkan group/channel yang anda urus.",
        parse_mode=None,
        reply_markup=_groups_manage_kb(),
    )


@router.callback_query(F.data == "groups_counter_noop")
async def cb_groups_counter_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data.startswith("toggle_group_"))
async def cb_toggle_group(callback: CallbackQuery):
    await callback.answer()
    uid      = callback.from_user.id
    group_id = int(callback.data.replace("toggle_group_", ""))
    groups   = _temp_groups.get(uid, [])
    selected = _temp_selected.get(uid, set())

    if group_id in selected:
        selected.discard(group_id)
    else:
        selected.add(group_id)
    _temp_selected[uid] = selected

    await callback.message.edit_reply_markup(reply_markup=groups_selection_kb(groups, selected))


@router.callback_query(F.data == "save_groups")
async def cb_save_groups(callback: CallbackQuery, state: FSMContext):
    uid      = callback.from_user.id
    groups   = _temp_groups.get(uid, [])
    selected = _temp_selected.get(uid, set())

    if not selected:
        await callback.answer(
            "⚠️ Belum ada kumpulan dipilih!\nTick sekurang-kurangnya satu kumpulan dahulu.",
            show_alert=True,
        )
        return

    await callback.answer("💾 Menyimpan pilihan...")
    selected_groups = [g for g in groups if g["id"] in selected]
    await db.save_selected_groups(uid, selected_groups)
    _temp_groups.pop(uid, None)
    _temp_selected.pop(uid, None)
    await state.clear()

    count = len(selected_groups)
    names = "\n".join(
        f"  • {g.get('title', 'Tanpa nama')[:35]}"
        for g in selected_groups[:10]
    )
    extra = f"\n  _...dan {count - 10} lagi_" if count > 10 else ""

    await callback.message.edit_text(
        f"✅ *{count} kumpulan berjaya dipilih untuk promote!*\n\n"
        f"{names}{extra}\n\n"
        f"_Tekan 🚀 Start Promote dalam Control Panel untuk mula._",
        parse_mode="Markdown",
        reply_markup=_groups_manage_kb(),
    )
