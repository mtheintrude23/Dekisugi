import logging
from discord.ext import tasks
from .database import db
from .utils import now_ts
from .systems.construction import finish_construction
from .systems.research import finish_research
from .systems.marches import resolve_marches
from .systems.events import ensure_seasonal_event
from .systems.trading import refresh_market_stock
log=logging.getLogger(__name__)
class KingdomScheduler:
    def __init__(self,bot):self.bot=bot
    async def _finish_due_jobs(self):
        async with await db.connect() as conn:
            cur=await conn.execute("SELECT DISTINCT user_id FROM construction_queue WHERE state='active' AND completes_at<=?",(now_ts(),));users={r["user_id"] for r in await cur.fetchall()}
            cur=await conn.execute("SELECT DISTINCT user_id FROM research_queue WHERE state='active' AND completes_at<=?",(now_ts(),));users|={r["user_id"] for r in await cur.fetchall()}
        for uid in users:
            await finish_construction(db,uid);await finish_research(db,uid)
    async def _expire_events(self):
        async with await db.connect() as conn:
            await conn.execute("UPDATE events SET state='completed' WHERE state='active' AND ends_at<=?", (now_ts(),))
            await conn.commit()
    @tasks.loop(seconds=30)
    async def worker(self):
        # Mỗi bước chạy độc lập: một bước lỗi không được chặn các bước còn lại.
        for step in (self._finish_due_jobs, lambda: resolve_marches(db), lambda: ensure_seasonal_event(db), lambda: refresh_market_stock(db), self._expire_events):
            try:
                await step()
            except Exception:
                log.exception("Kingdom scheduler step failed")
    async def start(self):
        if not self.worker.is_running():self.worker.start()
    async def close(self):
        if self.worker.is_running():self.worker.cancel()
