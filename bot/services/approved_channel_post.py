"""Single scheduled announcement to a channel owned by the requesting user.

No personal Telegram sessions, group discovery, repeated messages or bulk dispatch.
A caller must present an explicit one-time scheduling confirmation and use a
durable store with an atomic claim operation before invoking deliver().
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

@dataclass(frozen=True)
class ApprovedPost:
    owner_id: int
    channel_id: int
    text: str
    scheduled_at: datetime

def validate(post, now):
    if post.owner_id <= 0 or post.channel_id >= 0:
        raise ValueError("Invalid owner or channel")
    if not post.text.strip() or len(post.text) > 4000:
        raise ValueError("Text must contain 1–4000 characters")
    if post.scheduled_at.tzinfo is None or now.tzinfo is None:
        raise ValueError("Timezone required")
    if post.scheduled_at < now + timedelta(minutes=5):
        raise ValueError("Schedule at least five minutes ahead")
    if post.scheduled_at > now + timedelta(days=30):
        raise ValueError("Schedule within thirty days")

async def verify_channel_owner(bot, post):
    chat = await bot.get_chat(post.channel_id)
    if chat.type != "channel" or chat.id != post.channel_id:
        raise PermissionError("Only an owned channel is supported")
    me = await bot.get_me()
    owner = await bot.get_chat_member(chat.id, post.owner_id)
    member = await bot.get_chat_member(chat.id, me.id)
    if owner.status != "creator":
        raise PermissionError("Requesting account must own the channel")
    if member.status != "administrator" or not getattr(member, "can_post_messages", False):
        raise PermissionError("Bot must have channel posting permission")

async def approve(bot, store, post, *, confirmed, now=None):
    """Store exactly one confirmed pending post; store must enforce uniqueness."""
    now = now or datetime.now(timezone.utc)
    if confirmed is not True:
        raise PermissionError("Explicit confirmation required")
    validate(post, now)
    await verify_channel_owner(bot, post)
    return await store.insert_pending_once(post)

async def deliver(bot, store, job_id, *, now=None):
    """Claim once before sending. Ambiguous failures never retry automatically."""
    now = now or datetime.now(timezone.utc)
    post = await store.claim_due_once(job_id, now)
    if post is None:
        return "not_due_or_already_claimed"
    try:
        if post.scheduled_at > now or now - post.scheduled_at > timedelta(hours=1):
            await store.finish(job_id, "expired")
            return "expired"
        await verify_channel_owner(bot, post)
    except Exception:
        await store.finish(job_id, "authorization_failed")
        return "authorization_failed"
    try:
        receipt = await bot.send_message(post.channel_id, post.text, parse_mode=None)
    except Exception:
        await store.finish(job_id, "delivery_unconfirmed")
        return "delivery_unconfirmed"
    await store.finish(job_id, "sent", message_id=receipt.message_id)
    return "sent"
