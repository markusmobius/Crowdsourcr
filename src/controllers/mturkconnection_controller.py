from sqlalchemy import select
from models import MTurkConnection
from database import mturk_connection
from .bonus_controller import BonusController

SETTINGS_ROW_ID = 1


class MTurkConnectionController(object):
    def __init__(self, db):
        self.db = db
        self.bonus_controller = BonusController(db)

    def create(self, d):
        mtconn = MTurkConnection(**d)
        self.update(mtconn)
        return mtconn
        
    def update(self, mtconn):
        with self.db.write() as conn:
            current = conn.scalar(select(mturk_connection.c.settings).where(mturk_connection.c.id == SETTINGS_ROW_ID))
            if current is None:
                conn.execute(mturk_connection.insert().values(id=SETTINGS_ROW_ID, settings=mtconn.serialize()))
            else:
                conn.execute(mturk_connection.update().where(mturk_connection.c.id == SETTINGS_ROW_ID)
                             .values(settings={**current, **mtconn.serialize()}))

    def get_settings(self):
        """The stored settings as a dict, or None before they have been saved."""
        with self.db.read() as conn:
            return conn.scalar(select(mturk_connection.c.settings).where(mturk_connection.c.id == SETTINGS_ROW_ID))

    def get_hit_id(self) :
        d = self.get_settings()
        return d['hitid'] if d else None

    def get_by_email(self, email=None, environment="development"):
        d = self.get_settings()
        if not d:
            return None
        else:
            d['email'] = email
            d['environment']=environment
            return MTurkConnection.deserialize(d)

    async def begin_run_async(self, email=None, max_assignments=1, url="", environment="development"):
        mt_conn = self.get_by_email(email=email, environment=environment)
        is_authed = await mt_conn.try_auth() if mt_conn else False
        if is_authed and await mt_conn.begin_run_async(max_assignments=max_assignments, url=url):
            self.update(mt_conn)

    async def end_run_async(self, email=None, bonus={}, environment="development") :
        mt_conn = self.get_by_email(email=email, environment=environment)
        already_paid = self.bonus_controller.get_paid_workers()
        paid_bonus = await mt_conn.end_run_async(bonus=bonus, already_paid=already_paid)
        self.bonus_controller.add_paid_bonuses(paid_bonus)
        self.update(mt_conn)

    def get_all(self, environment="development"):
        d = self.get_settings()
        if d :
            d['environment']=environment
            yield MTurkConnection.deserialize(d)
        
    def make_payments(self, email=None, environment="development"):
        from controllers import CHITController
        if email != None:
            mt_conn = self.get_by_email(email=email,
                                        environment=environment)
            submitted_assignments = mt_conn.get_payments_to_make()
            mt_conn.make_payments(assignment_ids=[a[0] for a in submitted_assignments if CHITController.secret_code_matches(db=self.db,worker_id=a[1], secret_code=a[2])])
        else:
            for mt_conn in self.get_all(environment=environment):
                submitted_assignments = mt_conn.get_payments_to_make()
                mt_conn.make_payments(assignment_ids=[a[0] for a in submitted_assignments if CHITController.secret_code_matches(db=self.db,worker_id=a[1], secret_code=a[2].strip())])

    def add_assignment(self, extra_assignments=0, email=None, environment="development"):
        mt_conn = self.get_by_email(email=email, environment=environment)
        if mt_conn :
            mt_conn.add_assignment(extra_assignments=extra_assignments)
            
