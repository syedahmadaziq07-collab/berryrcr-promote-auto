"""Permission-based daily posts to a user's own Telegram channel; no personal-account sessions."""
import asyncio
import logging
from datetime import datetime, timezone
from services.supabase_service import get_client

logger = logging.getLogger(__name__)

async def authorized(bot, owner_id, chat_id):
    chat = await bot.get_chat(chat_id)
    if chat.type != "channel":
        return False
    me = await bot.get_me()
    owner = await bot.get_chat_member(chat_id, owner_id)
    member = await bot.get_chat_member(chat_id, me.id)
    return owner.status == "creator" and member.status == "administrator" and bool(getattr(member, "can_post_messages", False))

async def publish(bot, owner_id, chat_id):
    client = await get_client()
    if not await authorized(bot, owner_id, chat_id):
        await client.table("authorized_channel_posts").update({"enabled": False, "last_result": "permission_revoked"}).eq("owner_id", owner_id).eq("chat_id", chat_id).execute()
        return "permission_revoked"
    claim = await client.rpc("claim_authorized_channel_post", {"p_owner": owner_id, "p_chat": chat_id}).execute()
    row = claim.data
    if not row:
        return "not_due_or_disabled"
    try:
        await bot.send_message(chat_id, row["body"], parse_mode=None, disable_web_page_preview=True)
    except Exception as exc:
        logger.warning("Authorized post not confirmed: %s", type(exc).__name__)
        await client.table("authorized_channel_posts").update({"last_result": "delivery_unconfirmed"}).eq("owner_id", owner_id).eq("chat_id", chat_id).execute()
        return "delivery_unconfirmed"
    await client.table("authorized_channel_posts").update({"last_sent_at": datetime.now(timezone.utc).isoformat(), "last_result": "sent"}).eq("owner_id", owner_id).eq("chat_id", chat_id).execute()
    return "sent"

async def daily_publish(bot):
    client = await get_client()
    rows = (await client.table("authorized_channel_posts").select("owner_id,chat_id").eq("enabled", True).order("last_attempt_at", nullsfirst=True).limit(5).execute()).data or []
    result = {"sent": 0, "skipped": 0, "unconfirmed": 0}
    for row in rows:
        try:
            status = await asyncio.wait_for(publish(bot, row["owner_id"], row["chat_id"]), timeout=9)
            result["sent" if status == "sent" else "unconfirmed" if status == "delivery_unconfirmed" else "skipped"] += 1
        except Exception as exc:
            logger.warning("Daily authorized post failed: %s", type(exc).__name__)
            result["unconfirmed"] += 1
    return result
