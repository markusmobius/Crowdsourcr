from sqlalchemy import select
from models import CType
from database import modules

def _row_to_dict(row) :
    return {'name' : row.name,
            'header' : row.header,
            'contentUpdate' : row.content_update,
            'isomorphicModule' : row.isomorphic_module,
            'questions' : row.questions}

class CTypeController(object) :
    def __init__(self, db) :
        self.db = db
    def get_names(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(modules.c.name)))
    def get_all_dicts(self) :
        with self.db.read() as conn :
            return {r.name : _row_to_dict(r) for r in conn.execute(select(modules))}
    def get_by_name(self, name) :
        with self.db.read() as conn :
            row = conn.execute(select(modules).where(modules.c.name == name)).first()
        return CType.from_dict(_row_to_dict(row)) if row else None
    def get_by_names(self, names) :
        return {name : self.get_by_name(name) for name in names}
    def create(self, d) :
        c = CType.from_dict(d)
        d = c.to_dict()
        with self.db.write() as conn :
            conn.execute(modules.insert().values(name=d['name'],
                                                 header=d['header'],
                                                 content_update=d['contentUpdate'],
                                                 isomorphic_module=d['isomorphicModule'],
                                                 questions=d['questions']))
        return c
    def evaluate_module_conditions(self, module_responses={}):
        # module -> workerid -> {varname: response_value}
        return {module : self.get_by_name(module).evaluate_conditions(module_responses[module]) for module in module_responses}
    def getModuleVarnameValuetype(self):
        #create crosswalk from module->varname->valuetype
        crosswalk={}
        with self.db.read() as conn :
            rows = conn.execute(select(modules.c.name, modules.c.questions)).all()
        for row in rows:
            crosswalk[row.name]={}
            for question in row.questions:
                crosswalk[row.name][question['varname']]={"valuetype":question['valuetype'],"aprioripermissable":[]}
                if question['valuetype']=="categorical":
                    for c in question['content']:
                        if 'aprioripermissable' in c:
                            if c['aprioripermissable']==True:
                                crosswalk[row.name][question['varname']]["aprioripermissable"].append(c['value'])
        return crosswalk
    def getIsoModules(self):
        isoModules=dict()
        with self.db.read() as conn :
            rows = conn.execute(select(modules.c.name, modules.c.isomorphic_module)
                                .where(modules.c.isomorphic_module.is_not(None))).all()
        for row in rows:
            m1=row.name
            m2=row.isomorphic_module
            if m1 not in isoModules:
                isoModules[m1]=set()
            if m2 not in isoModules:
                isoModules[m2]=set()
            isoModules[m1].add(m2)
            isoModules[m2].add(m1)
        #now we augment modules to make sets complete (including indirect maps)
        augmentedIsoModules=dict()
        for module in isoModules:
            augmentedIsoModules[module]=set()
            alreadyTouched={module}
            lastTouched={module}
            while True:
                newLastTouched=set()
                for lastM in lastTouched:
                    for nextM in isoModules[lastM]:
                        if nextM not in alreadyTouched:
                            augmentedIsoModules[module].add(nextM)
                            newLastTouched.add(nextM)
                            alreadyTouched.add(nextM)
                if len(newLastTouched)==0:
                    break
                lastTouched=newLastTouched
        return augmentedIsoModules
