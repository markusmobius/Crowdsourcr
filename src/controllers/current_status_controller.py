from sqlalchemy import select, update
from database import current_status, worker_pings
from helpers import utcnow

class CurrentStatusController(object):
    """Tracks which HIT and task each worker is on, and when each HIT was last active."""
    def __init__(self, db):
        self.db = db
    def outstanding_hits(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(current_status.c.hitid)))
    def create_or_update(self, workerid=None, hitid=None, taskindex=None) :
        with self.db.write() as conn :
            result = conn.execute(update(current_status).where(current_status.c.workerid == workerid)
                                  .values(hitid=hitid, taskindex=taskindex))
            if result.rowcount == 0 :
                conn.execute(current_status.insert().values(workerid=workerid, hitid=hitid, taskindex=taskindex))
    def remove(self, workerid=None):
        with self.db.write() as conn :
            conn.execute(current_status.delete().where(current_status.c.workerid == workerid))
    def get_current_status(self, workerid=None):
        if not workerid :
            return None
        with self.db.read() as conn :
            row = conn.execute(select(current_status).where(current_status.c.workerid == workerid)).mappings().first()
        return dict(row) if row else None
    def record_ping(self, hitid) :
        with self.db.write() as conn :
            result = conn.execute(update(worker_pings).where(worker_pings.c.hitid == hitid).values(lastping=utcnow()))
            if result.rowcount == 0 :
                conn.execute(worker_pings.insert().values(hitid=hitid, lastping=utcnow()))
    def get_pings(self) :
        """[{'hitid', 'lastping'}], oldest ping first."""
        with self.db.read() as conn :
            return [dict(r) for r in conn.execute(select(worker_pings).order_by(worker_pings.c.lastping)).mappings()]
