import models
from .cdocument_controller import CDocumentController
from .chit_controller import CHITController
from .ctask_controller import CTaskController
from .ctype_controller import CTypeController
from .event_controller import EventController
from .set_controller import SetController


class SurveyError(Exception):
    """A survey XML that is well-formed but cannot be used."""


class XMLTaskController(object):
    def __init__(self, db):
        self.db = db
    def xml_process(self, xml_path=None) :
        return models.XMLTask(xml_path)

    def dropDB(self) :
        """Deletes the current survey and all worker data; keeps admins, events and MTurk settings."""
        self.db.clear_survey()

    def import_survey(self, xmltask, filename) :
        """Replaces the current survey with the given one. Nothing changes if the survey cannot be imported."""
        modules = list(xmltask.get_modules())
        tasks = list(xmltask.get_tasks())
        hits = list(xmltask.get_hits())
        sets = list(xmltask.get_sets())
        if not modules :
            raise SurveyError("Survey has no modules.")
        if not tasks :
            raise SurveyError("Survey has no tasks.")
        if not hits :
            raise SurveyError("Survey has no cHits.")
        if not xmltask.docs :
            raise SurveyError("Survey has no docs.")
        with self.db.write() :
            self.dropDB()
            EventController(self.db).add_event("Uploaded: " + filename)
            for module in modules :
                CTypeController(self.db).create(module)
            for task in tasks :
                CTaskController(self.db).create(task)
            for hit in hits :
                CHITController(self.db).create(hit)
            for sset in sets :
                SetController(self.db).create(sset)
            for name, doc in xmltask.docs.items() :
                CDocumentController(self.db).create(name, doc)
            check_isomorphisms(modules, tasks)


def check_isomorphisms(modules, tasks) :
    isoModules=dict()
    for module in modules:
        if module.get("isomorphicModule")!=None:
            m1=module["name"]
            m2=module["isomorphicModule"]
            isoModules.setdefault(m1, set()).add(m2)
            isoModules.setdefault(m2, set()).add(m1)
    isoTasks={task["taskid"] : task["isomorphicTask"] for task in tasks if task.get("isomorphicTask")!=None}
    isoTaskModules={task["taskid"] : task["modules"] for task in tasks}
    for taskid in isoTaskModules:
        if taskid in isoTasks:
            mappedTaskId=isoTasks[taskid]
            if mappedTaskId not in isoTaskModules:
                raise SurveyError("task "+taskid+" is isomorphic to task "+mappedTaskId+", which does not exist")
            if len(isoTaskModules[taskid])!=len(isoTaskModules[mappedTaskId]):
                raise SurveyError("task "+taskid+ " is not isomorphic to task "+mappedTaskId+" : different module count")
            for i in range(len(isoTaskModules[taskid])):
                m1=isoTaskModules[taskid][i]
                m2=isoTaskModules[mappedTaskId][i]
                #make sure m1 and m2 are isomorphic
                lastTouched={m1}
                alreadyTouched={m1}
                mappedModule=False
                while True:
                    nextLastTouched=set()
                    for m3 in lastTouched:
                        if m3 not in isoModules:
                            continue
                        if m2 in isoModules[m3]:
                            mappedModule=True
                            break
                        for m4 in isoModules[m3]:
                            if m4 not in alreadyTouched:
                                alreadyTouched.add(m4)
                                nextLastTouched.add(m4)
                    if mappedModule:
                        break
                    if len(nextLastTouched)==0:
                        break
                    lastTouched=nextLastTouched
                if not mappedModule:
                    raise SurveyError("task "+taskid+ " is not isomorphic to task "+mappedTaskId+" : module "+m1+" is not isomorphic with module "+m2)
