"""Pure preview validation for a single owner-approved channel announcement."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import UUID
from .approved_channel_post import ApprovedPost, validate

MYT = timezone(timedelta(hours=8))

def parse_myt(raw, now):
    if len(raw) != 16:
        raise ValueError("Use YYYY-MM-DD HH:MM")
    scheduled = datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=MYT)
    if scheduled < now + timedelta(minutes=10) or scheduled > now + timedelta(days=30):
        raise ValueError("Choose 10 minutes to 30 days ahead")
    return scheduled

def digest(post):
    snapshot = [post.owner_id, post.channel_id, post.scheduled_at.astimezone(timezone.utc).isoformat(), post.text]
    return sha256(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def make_preview(owner, channel, text, scheduled, nonce, now):
    post = ApprovedPost(owner, channel, text, scheduled)
    validate(post, now)
    if len(text.encode("utf-16-le")) // 2 > 3500:
        raise ValueError("Draft too long for full preview")
    return {
        "approved_nonce": UUID(str(nonce)).hex,
        "approved_channel_id": channel,
        "approved_at": scheduled.isoformat(),
        "approved_digest": digest(post),
    }

def confirm_preview(data, owner, nonce, current_text, now):
    if data.get("approved_nonce") != UUID(str(nonce)).hex:
        raise ValueError("Preview expired or replaced")
    post = ApprovedPost(owner, int(data["approved_channel_id"]), current_text,
                        datetime.fromisoformat(data["approved_at"]))
    validate(post, now)
    if digest(post) != data.get("approved_digest"):
        raise ValueError("Draft or destination changed")
    return post
