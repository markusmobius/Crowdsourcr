import models
import app_config
from sqlalchemy import select
from database import admins

class AdminController(object):
    def __init__(self, db) :
        self.db = db
    def get_emails(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(admins.c.email).order_by(admins.c.email)))
    def get_by_email(self, email) :
        if not email :
            return None
        a = self._get_by_email(email)
        if not a and email in app_config.superadmins :
            return self.create({'email' : email})
        return a
    def _get_by_email(self, email) :
        with self.db.read() as conn :
            found = conn.scalar(select(admins.c.email).where(admins.c.email == email))
        return models.Admin(found) if found else None
    def create(self, d) :
        email = str(d.get('email', '')).strip()
        if not email :
            raise ValueError("Admin email is required.")
        with self.db.write() as conn :
            if conn.scalar(select(admins.c.email).where(admins.c.email == email)) is None :
                conn.execute(admins.insert().values(email=email))
        return models.Admin(email)
    def remove(self, d) :
        with self.db.write() as conn :
            conn.execute(admins.delete().where(admins.c.email == d.get('email')))
