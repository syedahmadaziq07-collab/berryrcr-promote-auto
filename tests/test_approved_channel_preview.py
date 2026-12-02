from datetime import datetime, timedelta, timezone
from uuid import uuid4
import unittest
from bot.services.approved_channel_preview import parse_myt, make_preview, confirm_preview

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 2, 10, tzinfo=timezone.utc)
        self.when = parse_myt("2026-12-02 19:00", self.now)
        self.nonce = uuid4().hex
        self.data = make_preview(101, -10001, "Hello", self.when, self.nonce, self.now)

    def test_myt(self):
        self.assertEqual(self.when.astimezone(timezone.utc).hour, 11)

    def test_exact_snapshot(self):
        post = confirm_preview(self.data, 101, self.nonce, "Hello", self.now)
        self.assertEqual(post.channel_id, -10001)
        self.assertEqual(post.text, "Hello")

    def test_modified_draft(self):
        with self.assertRaises(ValueError):
            confirm_preview(self.data, 101, self.nonce, "Changed", self.now)

    def test_other_user(self):
        with self.assertRaises(ValueError):
            confirm_preview(self.data, 102, self.nonce, "Hello", self.now)

    def test_replaced_nonce(self):
        with self.assertRaises(ValueError):
            confirm_preview(self.data, 101, uuid4().hex, "Hello", self.now)

    def test_changed_channel(self):
        with self.assertRaises(ValueError):
            confirm_preview(dict(self.data, approved_channel_id=-10002), 101, self.nonce, "Hello", self.now)

    def test_expired(self):
        with self.assertRaises(ValueError):
            confirm_preview(self.data, 101, self.nonce, "Hello", self.when)

    def test_too_soon(self):
        with self.assertRaises(ValueError):
            parse_myt("2026-12-02 18:05", self.now)

    def test_long_preview(self):
        with self.assertRaises(ValueError):
            make_preview(101, -10001, "😀"*1800, self.when, self.nonce, self.now)
