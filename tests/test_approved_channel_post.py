"""Offline tests: no Telegram network requests or production records."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from bot.services.approved_channel_post import ApprovedPost, approve, deliver

class TestApprovedPost(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.post = ApprovedPost(123, -1001234, "Announcement", self.now + timedelta(hours=1))
        self.bot = AsyncMock()
        self.bot.get_chat.return_value = SimpleNamespace(type="channel", id=self.post.channel_id)
        self.bot.get_me.return_value = SimpleNamespace(id=5)
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status="creator"),
            SimpleNamespace(status="administrator", can_post_messages=True),
        ]
        self.bot.send_message.return_value = SimpleNamespace(message_id=8)
        self.store = AsyncMock()
        self.store.insert_pending_once.return_value = "job"
        self.store.claim_due_once.return_value = self.post

    async def test_requires_confirmation(self):
        with self.assertRaises(PermissionError):
            await approve(self.bot, self.store, self.post, confirmed=False, now=self.now)
        self.store.insert_pending_once.assert_not_awaited()

    async def test_approval_does_not_send(self):
        result = await approve(self.bot, self.store, self.post, confirmed=True, now=self.now)
        self.assertEqual(result, "job")
        self.bot.send_message.assert_not_awaited()

    async def test_rejects_nonowner(self):
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status="administrator"),
            SimpleNamespace(status="administrator", can_post_messages=True),
        ]
        with self.assertRaises(PermissionError):
            await approve(self.bot, self.store, self.post, confirmed=True, now=self.now)
        self.store.insert_pending_once.assert_not_awaited()

    async def test_only_one_send_after_claim(self):
        self.store.claim_due_once.side_effect = [self.post, None]
        self.assertEqual(await deliver(self.bot, self.store, "job", now=self.post.scheduled_at), "sent")
        self.assertEqual(await deliver(self.bot, self.store, "job", now=self.post.scheduled_at), "not_due_or_already_claimed")
        self.bot.send_message.assert_awaited_once()

    async def test_revoked_permission_prevents_delivery(self):
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status="member"),
            SimpleNamespace(status="administrator", can_post_messages=True),
        ]
        self.assertEqual(await deliver(self.bot, self.store, "job", now=self.post.scheduled_at), "authorization_failed")
        self.bot.send_message.assert_not_awaited()

    async def test_ambiguous_failure_not_retried(self):
        self.bot.send_message.side_effect = TimeoutError()
        self.store.claim_due_once.side_effect = [self.post, None]
        self.assertEqual(await deliver(self.bot, self.store, "job", now=self.post.scheduled_at), "delivery_unconfirmed")
        self.assertEqual(await deliver(self.bot, self.store, "job", now=self.post.scheduled_at), "not_due_or_already_claimed")
        self.bot.send_message.assert_awaited_once()

if __name__ == "__main__":
    unittest.main()
