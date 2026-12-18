import os
import sys

from sqlalchemy import select, update

import Settings
 
sys.path.insert(0, Settings.CONFIG_PATH)
import app_config
sys.path.pop(0)
from app import database_url
from database import Database, modules, tasks
config_filename="config_jared.json.production"
do_implement=False
 

def mapIsoName(name):
    frags=name.split('_')
    if frags[-1]=="dem":
        frags[-1]="rep"
        return "_".join(frags)
    else:
        if frags[-1]=="rep":
            frags[-1]="dem"
            return "_".join(frags)
        else:
            return None



def main():
    app_config.populate_config(config_filename)
    db = Database(database_url())
    with db.write() as conn:
        print("MODULES:")
        for name in conn.scalars(select(modules.c.name)).all():
            isoName=mapIsoName(name)
            if do_implement:
                conn.execute(update(modules).where(modules.c.name == name).values(isomorphic_module=isoName))
            if isoName!=None:
                print("setting isomorphicModule of module "+name+" to "+isoName)
            else:
                print("skipping module "+name)

        print("TASKS:")
        for taskid in conn.scalars(select(tasks.c.taskid)).all():
            isoName=mapIsoName(taskid)
            if do_implement:
                conn.execute(update(tasks).where(tasks.c.taskid == taskid).values(isomorphic_task=isoName))
            if isoName!=None:
                print("setting isomorphicTask of task "+taskid+" to "+isoName)
            else:
                print("skipping task "+taskid)

if __name__ == "__main__":
    main()
