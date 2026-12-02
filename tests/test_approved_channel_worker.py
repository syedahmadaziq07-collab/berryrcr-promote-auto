import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from types import SimpleNamespace
from datetime import datetime, timezone
from bot.services.approved_channel_worker import tick

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = MagicMock()
        self.query = self.client.table.return_value.select.return_value
        self.query.eq.return_value = self.query
        self.query.lte.return_value = self.query
        self.query.order.return_value = self.query
        self.query.limit.return_value = self.query
        self.query.execute = AsyncMock()
        self.bot = AsyncMock()
        self.now = datetime(2026,12,2,12,tzinfo=timezone.utc)

    async def test_no_owner_no_dispatch(self):
        with self.assertRaises(ValueError):
            await tick(self.bot, self.client, 0, now=self.now)
        self.client.table.assert_not_called()

    async def test_empty_queue(self):
        self.query.execute.return_value = SimpleNamespace(data=[])
        with patch("bot.services.approved_channel_worker.deliver", new_callable=AsyncMock) as deliver:
            result = await tick(self.bot,self.client,123,now=self.now)
            self.assertEqual(result["attempted"],0)
            deliver.assert_not_awaited()
            self.query.eq.assert_any_call("owner_id",123)
            self.query.eq.assert_any_call("state","pending")
            self.query.limit.assert_called_once_with(1)

    async def test_one_due_job_only(self):
        self.query.execute.return_value = SimpleNamespace(data=[{"id":"first"},{"id":"second"}])
        with patch("bot.services.approved_channel_worker.deliver", new_callable=AsyncMock) as deliver:
            deliver.return_value = "sent"
            result = await tick(self.bot,self.client,123,now=self.now)
            self.assertEqual(result,{"attempted":1,"outcome":"sent"})
            deliver.assert_awaited_once()
            self.assertEqual(deliver.call_args.args[2],"first")
