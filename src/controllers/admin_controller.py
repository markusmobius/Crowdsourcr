import models
import app_config

class AdminController(object):
    def __init__(self, db) :
        self.db = db
        self.db.admin.create_index('email', unique=True)
    def get_emails(self) :
        res = self.db.admin.find({}, {'email' : True})
        return [r['email'] for r in res]
    def get_by_email(self, email) :
        if not email :
            return None
        a = self._get_by_email(email)
        if not a and email in app_config.superadmins :
            return self.create({'email' : email})
        return a
    def _get_by_email(self, email) :
        d = self.db.admin.find_one({'email' : email})
        return models.Admin.from_dict(d) if d else None
    def create(self, d) :
        email = str(d.get('email', '')).strip()
        if not email :
            raise ValueError("Admin email is required.")
        c = models.Admin(email)
        self.db.admin.update_one({'email' : c.email}, {'$set' : c.to_dict()}, upsert=True)
        return c
    def remove(self, d) :
        self.db.admin.delete_one({'email' : d.get('email')})
