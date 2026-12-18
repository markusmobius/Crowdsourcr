import models

class XMLTaskController(object):
    def __init__(self, db):
        self.db = db
    def xml_process(self, xml_path=None) :
        return models.XMLTask(xml_path)

    def dropDB(self) :
        """Deletes the current survey and all worker data; keeps admins, events and MTurk settings."""
        self.db.clear_survey()
