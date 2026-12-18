from sqlalchemy import select
from database import bonus_info, paid_bonus

class BonusController(object):
    """Bonus calculated at the end of a run, and bonuses paid on MTurk."""
    def __init__(self, db):
        self.db = db
    def replace_bonus_info(self, worker_bonus_info) :
        with self.db.write() as conn :
            conn.execute(bonus_info.delete())
            rows = [{'workerid' : wid,
                     'percent' : info['pct'],
                     'explanation' : info['exp'],
                     'possible' : info['poss'],
                     'earned' : info['earn'],
                     'rawpct' : info['rawpct'],
                     'best' : info['best']}
                    for wid, info in worker_bonus_info.items()]
            if rows :
                conn.execute(bonus_info.insert(), rows)
    def get_bonus_info(self) :
        with self.db.read() as conn :
            return [dict(r) for r in conn.execute(select(bonus_info)).mappings()]
    def get_paid_bonuses(self) :
        with self.db.read() as conn :
            return [dict(r) for r in conn.execute(select(paid_bonus.c.workerid, paid_bonus.c.percent, paid_bonus.c.amount,
                                                         paid_bonus.c.assignmentid).order_by(paid_bonus.c.id)).mappings()]
    def get_paid_workers(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(paid_bonus.c.workerid)))
    def add_paid_bonuses(self, paid) :
        if paid :
            with self.db.write() as conn :
                conn.execute(paid_bonus.insert(), [{k : p.get(k) for k in ('workerid', 'percent', 'amount', 'assignmentid')}
                                                   for p in paid])
