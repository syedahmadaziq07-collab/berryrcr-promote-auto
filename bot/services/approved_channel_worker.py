"""Bounded, owner-only pilot tick for approved one-time channel announcements."""
from datetime import datetime, timezone
import asyncio
from .approved_channel_post import deliver
from .approved_channel_store import ApprovedChannelStore

async def tick(bot, client, owner_id, *, now=None):
    if owner_id <= 0:
        raise ValueError("Pilot owner not configured")
    now = now or datetime.now(timezone.utc)
    result = await client.table("approved_channel_posts").select("id").eq("owner_id", owner_id).eq("state", "pending").lte("scheduled_at", now.isoformat()).order("scheduled_at").limit(1).execute()
    rows = result.data or []
    if not rows:
        return {"attempted": 0, "outcome": "no_due_job"}
    # Never automatically retry a send or release an ambiguous claimed record.
    try:
        outcome = await asyncio.wait_for(deliver(bot, ApprovedChannelStore(client), rows[0]["id"], now=now), timeout=25)
    except asyncio.TimeoutError:
        outcome = "timeout_check_manually"
    return {"attempted": 1, "outcome": outcome}
