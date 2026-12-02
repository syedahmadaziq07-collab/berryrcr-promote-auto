"""Server-only adapter for explicitly approved, one-time owned-channel posts."""
from datetime import datetime, timezone
from uuid import UUID
from .approved_channel_post import ApprovedPost

class ApprovedChannelStore:
    def __init__(self, client, confirmation_id=None):
        self.client = client
        self.confirmation_id = str(UUID(str(confirmation_id))) if confirmation_id else None

    async def insert_pending_once(self, post):
        if not self.confirmation_id:
            raise ValueError("A unique confirmation ID is required")
        table = self.client.table("approved_channel_posts")
        row = {"id": self.confirmation_id, "owner_id": post.owner_id,
               "channel_id": post.channel_id, "body": post.text,
               "scheduled_at": post.scheduled_at.isoformat(), "state": "pending"}
        try:
            await table.insert(row).execute()
        except Exception:
            # Only accept an exact replay of the same confirmation; never replace a job.
            res = await self.client.table("approved_channel_posts").select(
                "id,owner_id,channel_id,body,scheduled_at"
            ).eq("id", self.confirmation_id).eq("owner_id", post.owner_id).limit(1).execute()
            found = (res.data or [None])[0]
            if not found or found["channel_id"] != post.channel_id or found["body"] != post.text or datetime.fromisoformat(found["scheduled_at"]) != post.scheduled_at:
                raise
        return self.confirmation_id

    async def claim_due_once(self, job_id, now):
        res = await self.client.rpc("claim_approved_channel_post", {"p_id": str(UUID(str(job_id)))}).execute()
        if not res.data:
            return None
        row = res.data[0]
        return ApprovedPost(row["owner_id"], row["channel_id"], row["body"], datetime.fromisoformat(row["scheduled_at"]))

    async def finish(self, job_id, state, message_id=None):
        if state not in {"sent","expired","authorization_failed","delivery_unconfirmed"}:
            raise ValueError("Invalid terminal state")
        values = {"state": state, "finished_at": datetime.now(timezone.utc).isoformat(), "message_id": message_id}
        res = await self.client.table("approved_channel_posts").update(values).eq("id", str(UUID(str(job_id)))).eq("state","claimed").execute()
        if not res.data:
            raise RuntimeError("Completion not confirmed")

    async def cancel(self, owner_id, job_id):
        res = await self.client.table("approved_channel_posts").update({
            "state": "cancelled", "finished_at": datetime.now(timezone.utc).isoformat()
        }).eq("id", str(UUID(str(job_id)))).eq("owner_id", owner_id).eq("state", "pending").execute()
        return bool(res.data)
