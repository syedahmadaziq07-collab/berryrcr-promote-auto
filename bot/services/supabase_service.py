import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from supabase import acreate_client, AsyncClient
from config import SUPABASE_URL, SUPABASE_KEY

logger = logging.getLogger(__name__)
_client: AsyncClient | None = None
_request_client: ContextVar[dict | None] = ContextVar("supabase_request_client", default=None)


async def _new_client() -> AsyncClient:
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL dan SUPABASE_KEY mesti ditetapkan dalam .env")
    client = await acreate_client(SUPABASE_URL, SUPABASE_KEY)
    logger.info("Supabase client berjaya diinisialisasi.")
    return client


async def get_client() -> AsyncClient:
    global _client
    scope = _request_client.get()
    if scope is not None:
        if scope.get("client") is None:
            async with scope["lock"]:
                if scope.get("client") is None:
                    scope["client"] = await _new_client()
        return scope["client"]
    if _client is None:
        _client = await _new_client()
    return _client


async def _close(client: AsyncClient) -> None:
    try:
        closer = getattr(client, "aclose", None)
        if callable(closer):
            await closer()
        else:
            await client.postgrest.aclose()
    except Exception as exc:
        logger.warning("Supabase client cleanup failed: %s", type(exc).__name__)


@asynccontextmanager
async def request_client_scope():
    """Keep one client per webhook invocation and close it before its loop ends."""
    import asyncio
    scope = {"client": None, "lock": asyncio.Lock()}
    token = _request_client.set(scope)
    try:
        yield
    finally:
        try:
            if scope["client"] is not None:
                await _close(scope["client"])
        finally:
            _request_client.reset(token)


async def close_client():
    global _client
    client, _client = _client, None
    if client is not None:
        await _close(client)
