from sqlalchemy import func, select
from models import SET
from database import set_members

class SetController(object):
    def __init__(self, db):
        self.db = db
    def create(self, d):
        set = SET.deserialize(d)
        with self.db.write() as conn :
            conn.execute(set_members.insert().values(**set.serialize()))
        return set
    def get_sets_names(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(set_members.c.name).order_by(set_members.c.id)))
    def get_set_count(self) :
        with self.db.read() as conn :
            return conn.scalar(select(func.count()).select_from(set_members))
    def get_set_by_name(self, name):
        with self.db.read() as conn :
            row = conn.execute(select(set_members.c.name, set_members.c.member)
                               .where(set_members.c.name == name).order_by(set_members.c.id)).mappings().first()
        return SET.deserialize(dict(row)) if row else None
    def get_set_members(self,name):
        with self.db.read() as conn :
            return list(conn.scalars(select(set_members.c.member)
                                     .where(set_members.c.name == name).order_by(set_members.c.id)))
