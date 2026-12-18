from sqlalchemy import select
from database import events
from helpers import utcnow

class EventController(object):
    """Keeps track of a basic event log."""
    def __init__(self, db):
        self.db = db
    def add_event(self, event) :
        """'Event' is just a string."""
        with self.db.write() as conn :
            conn.execute(events.insert().values(date=utcnow(), event=str(event)))
    def get_events(self, limit=None) :
        """Events in chronological order; with a limit, only the most recent ones."""
        query = select(events.c.date, events.c.event).order_by(events.c.date.desc(), events.c.id.desc())
        if limit is not None :
            query = query.limit(limit)
        with self.db.read() as conn :
            rows = [dict(r) for r in conn.execute(query).mappings()]
        return rows[::-1]
