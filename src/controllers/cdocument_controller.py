from sqlalchemy import select
from database import documents

class CDocumentController(object):
    def __init__(self, db):
        self.db = db
    def create(self, name, d):
        with self.db.write() as conn :
            conn.execute(documents.insert().values(name=name, content=d))
    def get_document_by_name(self, name):
        with self.db.read() as conn :
            row = conn.execute(select(documents.c.content).where(documents.c.name == name)).first()
        if row is None :
            raise KeyError(name)
        return row.content
