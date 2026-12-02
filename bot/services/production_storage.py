"""Production FSM metadata in Supabase. No credentials or message bodies are stored."""
import json
from datetime import datetime, timezone
from aiogram.fsm.storage.base import BaseStorage, StorageKey
from aiogram.fsm.state import State
from services.supabase_service import get_client

SAFE_FIELDS = {"target_id", "target_name", "waktu_mula", "expert_group_id", "expert_group_title",
               "approved_channel_id", "approved_nonce", "approved_at", "approved_digest"}
BLOCKED_STATES = ("BuatUserbotFSM:", "TransferUserbotFSM:", "LogMasukTokenFSM:", "GiftUserbotFSM:", "SettingsExtraFSM:")

class ProductionStorage(BaseStorage):
    @staticmethod
    def key(key: StorageKey) -> str:
        return json.dumps([key.bot_id, key.chat_id, key.user_id,
                           getattr(key, "thread_id", None),
                           getattr(key, "business_connection_id", None),
                           getattr(key, "destiny", "default")], separators=(",", ":"))

    async def _read(self, key):
        client = await get_client()
        result = await client.table("bot_fsm_state").select("state,data").eq(
            "storage_key", self.key(key)
        ).gt("expires_at", datetime.now(timezone.utc).isoformat()).limit(1).execute()
        return result.data[0] if result.data else {}

    async def _write(self, key, action, state=None, data=None):
        client = await get_client()
        result = await client.rpc("phase4_fsm_write", {
            "p_key": self.key(key), "p_action": action, "p_state": state, "p_data": data,
        }).execute()
        return result.data or {}

    @staticmethod
    def _safe(data):
        return {k: v for k, v in dict(data).items()
                if k in SAFE_FIELDS and isinstance(v, (str, int, bool, float, type(None)))}

    async def set_state(self, key, state=None):
        value = state.state if isinstance(state, State) else state
        if value and value.startswith(BLOCKED_STATES):
            value = None
        await self._write(key, "state", state=value)

    async def get_state(self, key):
        value = (await self._read(key)).get("state")
        return None if value and value.startswith(BLOCKED_STATES) else value

    async def set_data(self, key, data):
        await self._write(key, "data", data=self._safe(data))

    async def get_data(self, key):
        return self._safe((await self._read(key)).get("data") or {})

    async def update_data(self, key, data):
        return self._safe(await self._write(key, "merge", data=self._safe(data)))

    async def close(self):
        pass
