from sqlalchemy import func, select
from models import CTask
from database import tasks

def _row_to_dict(row) :
    return {'taskid' : row.taskid,
            'content' : row.content,
            'isomorphicTask' : row.isomorphic_task,
            'modules' : row.modules}

class CTaskController(object):
    def __init__(self, db):
        self.db = db
    def create(self, d):
        ctask = CTask.deserialize(d)
        with self.db.write() as conn :
            conn.execute(tasks.insert().values(taskid=ctask.taskid,
                                               content=ctask.content,
                                               isomorphic_task=ctask.isomorphicTask,
                                               modules=ctask.modules))
        return ctask
    def get_task_ids(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(tasks.c.taskid)))
    def get_task_count(self) :
        with self.db.read() as conn :
            return conn.scalar(select(func.count()).select_from(tasks))
    def get_task_by_id(self, taskid):
        with self.db.read() as conn :
            row = conn.execute(select(tasks).where(tasks.c.taskid == taskid)).first()
        return CTask.deserialize(_row_to_dict(row)) if row else None
    def get_task_modules(self) :
        """taskid -> list of module names."""
        with self.db.read() as conn :
            return {r.taskid : r.modules for r in conn.execute(select(tasks.c.taskid, tasks.c.modules))}
    def getIsoTasks(self):
        isoTasks=dict()
        with self.db.read() as conn :
            rows = conn.execute(select(tasks.c.taskid, tasks.c.isomorphic_task)
                                .where(tasks.c.isomorphic_task.is_not(None))).all()
        for row in rows:
            t1=row.taskid
            t2=row.isomorphic_task
            if t1 not in isoTasks:
                isoTasks[t1]=set()
            if t2 not in isoTasks:
                isoTasks[t2]=set()
            isoTasks[t1].add(t2)
            isoTasks[t2].add(t1)
        #now we augment tasks to make sets complete (including indirect maps)
        augmentedIsoTasks=dict()
        for task in isoTasks:
            augmentedIsoTasks[task]=set()
            alreadyTouched={task}
            lastTouched={task}
            while True:
                newLastTouched=set()
                for lastT in lastTouched:
                    for nextT in isoTasks[lastT]:
                        if nextT not in alreadyTouched:
                            augmentedIsoTasks[task].add(nextT)
                            newLastTouched.add(nextT)
                            alreadyTouched.add(nextT)
                if len(newLastTouched)==0:
                    break
                lastTouched=newLastTouched
        return augmentedIsoTasks
