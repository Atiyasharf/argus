import asyncio
import weakref

import asyncpg

from api.config import DATABASE_URL

# Keyed by event loop rather than a single module-level pool: an asyncpg.Pool is
# bound to the loop it was created on, and this codebase has two different loop
# lifetimes calling in here - a persistent loop that many calls share (uvicorn's
# main loop for every `async def` endpoint in api/main.py, and one loop reused for
# a Celery worker process's whole lifetime in api/tasks.py - both deliberately
# avoid the old asyncio.run()-per-call pattern, which tore down its loop, and thus
# any pool bound to it, after every single write) where pooling actually pays off,
# and short-lived ad hoc loops (bare asyncio.run() calls, mostly in api/tests/)
# that get a fresh single-connection pool each time and don't benefit from reuse.
# A WeakKeyDictionary means a short-lived loop's entry disappears on its own once
# that loop is garbage collected, rather than accumulating one dead entry per call.
_pools: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncpg.Pool]" = weakref.WeakKeyDictionary()


async def get_pool() -> asyncpg.Pool:
    loop = asyncio.get_running_loop()
    pool = _pools.get(loop)
    if pool is None:
        pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10)
        _pools[loop] = pool
    return pool
