"""Production pilot for the bot owner to validate authorized channel delivery."""
import logging
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message
from config import ADMIN_ID
from services.supabase_service import get_client
from services.authorized_publish import authorized, publish
import database as db

router = Router()
logger = logging.getLogger(__name__)

def permitted(message):
    return bool(ADMIN_ID and message.from_user and message.from_user.id == ADMIN_ID and message.chat.type == "private")

@router.message(Command("channel_setup"))
async def setup(message: Message):
    if not permitted(message):
        await message.answer("Channel publishing masih dalam pilot owner. Tiada bayaran diperlukan.")
        return
    try:
        args = message.text.split(maxsplit=1)[1]
        dest, body = args.split("|", 1)
        chat_id, body = int(dest.strip()), body.strip()
        if chat_id >= 0 or not 1 <= len(body) <= 3500:
            raise ValueError()
    except (ValueError, IndexError):
        await message.answer("Tambah bot sebagai admin dengan izin post pada channel milik kau. Format: /channel_setup -1001234567890 | Teks posting")
        return
    try:
        if not await authorized(message.bot, ADMIN_ID, chat_id):
            await message.answer("Channel mesti milik kau dan bot mesti diberi izin untuk post. Tiada akaun peribadi disambungkan.")
            return
        await db.ensure_user(ADMIN_ID, message.from_user.username or "", message.from_user.full_name or "")
        client = await get_client()
        await client.table("authorized_channel_posts").upsert({"owner_id": ADMIN_ID, "chat_id": chat_id, "body": body, "enabled": False}, on_conflict="owner_id").execute()
        await message.answer("Channel disahkan. Posting masih OFF. /channel_start untuk aktifkan posting harian, /channel_send untuk satu penghantaran sebenar, /channel_stop untuk henti.")
    except Exception as exc:
        logger.warning("Channel setup failed: %s", type(exc).__name__)
        await message.answer("Gagal sahkan channel. Semak ID dan permission bot.")

@router.message(Command("channel_start", "channel_stop", "channel_send", "channel_status"))
async def manage(message: Message):
    if not permitted(message):
        await message.answer("Channel publishing masih dalam pilot owner.")
        return
    action = message.text.split()[0].split("@")[0]
    try:
        client = await get_client()
        rows = (await client.table("authorized_channel_posts").select("chat_id,enabled,last_result,last_sent_at").eq("owner_id", ADMIN_ID).limit(1).execute()).data or []
        if not rows:
            await message.answer("Belum ada channel. Gunakan /channel_setup.")
            return
        row = rows[0]
        chat_id = row["chat_id"]
        if action == "/channel_stop":
            await client.table("authorized_channel_posts").update({"enabled": False}).eq("owner_id", ADMIN_ID).execute()
            await message.answer("Posting harian dihentikan. Penghantaran yang sedang berjalan mungkin sudah selesai.")
        elif action == "/channel_start":
            if not await authorized(message.bot, ADMIN_ID, chat_id):
                await message.answer("Kebenaran channel tidak sah.")
                return
            await client.table("authorized_channel_posts").update({"enabled": True}).eq("owner_id", ADMIN_ID).eq("chat_id", chat_id).execute()
            await message.answer("Posting harian ON. Maksimum sekali dalam 24 jam. /channel_send untuk uji penghantaran sebenar.")
        elif action == "/channel_send":
            result = await publish(message.bot, ADMIN_ID, chat_id)
            await message.answer({"sent": "Posting dihantar.", "permission_revoked": "Permission tidak sah; posting dihentikan.", "not_due_or_disabled": "Posting belum aktif atau sudah dicuba dalam 24 jam.", "delivery_unconfirmed": "Penghantaran belum disahkan. Semak channel; tiada retry automatik."}.get(result, "Status tidak diketahui."))
        else:
            await message.answer(f'Channel: {chat_id}\nEnabled: {row["enabled"]}\nLast result: {row["last_result"]}\nLast sent: {row["last_sent_at"] or "Belum"}')
    except Exception as exc:
        logger.warning("Channel management failed: %s", type(exc).__name__)
        await message.answer("Operasi tidak dapat disahkan. Semak /channel_status sebelum cuba lagi.")
