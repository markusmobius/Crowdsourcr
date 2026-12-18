import tornado.escape
from models import CResponse, CType
from helpers import Status
import jsonpickle
from sqlalchemy import func, select, update
from database import completed_hits, hits, modules, responses, set_members, tasks

def _row_to_dict(row) :
    return {'submitted' : row.submitted,
            'response' : row.response,
            'taskid' : row.taskid,
            'hitid' : row.hitid,
            'workerid' : row.workerid,
            'submitStatus' : row.submit_status}

class CResponseController(object):
    def __init__(self, db):
        self.db = db
    def create(self, d):
        cresponse = CResponse.deserialize(d)
        with self.db.write() as conn :
            conn.execute(responses.insert().values(submitted=cresponse.submitted,
                                                   response=cresponse.response,
                                                   taskid=cresponse.taskid,
                                                   hitid=cresponse.hitid,
                                                   workerid=cresponse.workerid,
                                                   submit_status=cresponse.submitStatus))
        return cresponse
    def set_submit_status(self, hitid, workerid, status) :
        with self.db.write() as conn :
            conn.execute(update(responses).where(responses.c.hitid == hitid, responses.c.workerid == workerid)
                         .values(submit_status=status))
    def get_latest_response(self, workerid, hitid, taskid) :
        """The most recently submitted response (list of module responses) of a worker for a task, or None."""
        with self.db.read() as conn :
            return conn.scalar(select(responses.c.response)
                               .where(responses.c.workerid == workerid, responses.c.hitid == hitid, responses.c.taskid == taskid)
                               .order_by(responses.c.submitted.desc(), responses.c.id.desc()).limit(1))
    def append_completed_task_info(self, **d) :
        with self.db.read() as conn :
            counts = dict(conn.execute(select(responses.c.submit_status, func.count()).group_by(responses.c.submit_status)).all())
        d['num_completed_tasks'] = counts.get(1, 0)
        d['num_inprocess_tasks'] = counts.get(0, 0)
        return d
    def get_reponse_info_by_worker(self, workerid):
        with self.db.read() as conn :
            return {'count' : conn.scalar(select(func.count()).select_from(responses).where(responses.c.workerid == workerid))}
    def get_hits_for_worker(self, workerid):
        with self.db.read() as conn :
            return list(conn.scalars(select(responses.c.hitid).where(responses.c.workerid == workerid)))
    def _responses_of(self, workers) :
        workers = set(workers)
        with self.db.read() as conn :
            rows = conn.execute(select(responses).order_by(responses.c.id)).all()
        return [r for r in rows if r.workerid in workers]
    def write_response_to_csv(self, csvwriter, completed_workers=[]) :
        for d in self._responses_of(completed_workers) :
            csvwriter.writerow([d.hitid, d.taskid, d.workerid, str(d.submitted),
                                tornado.escape.json_encode(d.response)])
    def write_task_submission_times_to_csv(self, csvwriter, completed_workers=[]) :
        csvwriter.writerow(['hitid', 'taskid', 'workerid', 'submitted_at'])
        for d in self._responses_of(completed_workers) :
            csvwriter.writerow([d.hitid, d.taskid, d.workerid, str(d.submitted)])
    def write_question_responses_to_csv(self, csvwriter, completed_workers=[]) :
        csvwriter.writerow(['hitid', 'taskid', 'workerid', 'module', 'varname', 'response'])
        for d in self._responses_of(completed_workers) :
            for module in d.response:
                for question_response in module['responses']:
                    response_string = question_response.get('response', None)
                    csvwriter.writerow([d.hitid, d.taskid, d.workerid, module['name'],
                                        question_response['varname'],
                                        response_string])

    def getBonusDetails(self,moduleVarnameValuetype={},isoTasks=dict(),isoModules=dict()):
        # load everything up front instead of querying per worker and task
        with self.db.read() as conn :
            hit_rows = conn.execute(select(hits.c.hitid, hits.c.tasks, hits.c.taskconditions).order_by(hits.c.id)).all()
            completed_workers = {}
            for c in conn.execute(select(completed_hits.c.hitid, completed_hits.c.worker_id)
                                  .where(completed_hits.c.valid.is_(True)).order_by(completed_hits.c.id)) :
                completed_workers.setdefault(c.hitid, []).append(c.worker_id)
            task_modules = {r.taskid : r.modules for r in conn.execute(select(tasks.c.taskid, tasks.c.modules))}
            module_dicts = {r.name : {'name' : r.name, 'header' : r.header, 'contentUpdate' : r.content_update,
                                      'isomorphicModule' : r.isomorphic_module, 'questions' : r.questions}
                            for r in conn.execute(select(modules))}
            sets = {}
            for s in conn.execute(select(set_members.c.name, set_members.c.member).order_by(set_members.c.id)) :
                sets.setdefault(s.name, []).append(s.member)
            first_response = {}
            latest_response = {}
            for r in conn.execute(select(responses.c.id, responses.c.taskid, responses.c.hitid, responses.c.workerid,
                                         responses.c.submitted, responses.c.response).order_by(responses.c.id)) :
                key = (r.taskid, r.hitid, r.workerid)
                first_response.setdefault(key, r.response)
                latest = latest_response.get(key)
                if latest is None or (r.submitted, r.id) >= latest[0] :
                    latest_response[key] = ((r.submitted, r.id), r.response)
        module_objects = {}
        def get_module(name) :
            if name not in module_objects :
                module_objects[name] = CType.from_dict(module_dicts[name])
            return module_objects[name]

        #cycle through hits
        crosswalk={} # format taskid -> module -> varname -> {"possibleWorkers":set(),"actualWorkers":dict(),"bonus":{}}
        for row in hit_rows:
            hitid=row.hitid
            tasks_of_hit=row.tasks
            taskconditions=row.taskconditions
            for workerid in completed_workers.get(hitid, []):
                #now we cycle through tasks
                for i,task in enumerate(tasks_of_hit):
                    includeTask=False
                    couldBeReached=False
                    if taskconditions[i]==None:
                        includeTask=True
                    else:
                        #check the task condition
                        condition=jsonpickle.decode(taskconditions[i])
                        allVariables=dict()
                        has_error=False
                        for v in condition.varlist:
                            if v=="$workerid":
                                allVariables["$workerid"]=workerid
                            else:
                                frags=v.split('*')
                                if len(frags)!=3:
                                    has_error=True
                                else:
                                    latest = latest_response.get((frags[0], hitid, workerid))
                                    if latest!=None:
                                        response=latest[1]
                                        for module in response:
                                            if module["name"]==frags[1]:
                                                for q in module["responses"]:
                                                    if q["varname"]==frags[2] and ("response" in q):
                                                        allVariables[v]=q["response"]
                                                        if q["response"] not in moduleVarnameValuetype[module["name"]][q["varname"]]["aprioripermissable"]:
                                                            couldBeReached=True
                        allSets=dict()
                        for s in condition.setlist:
                            allSets[s]=sets.get(s, [])
                        if has_error:
                            continue
                        else:
                            status=Status()
                            if condition.check_conditions(allVariables, allSets, status):
                                #this task was shown to the worker
                                includeTask=True
                    #check if task was reached or could have been reached
                    if includeTask or couldBeReached:
                        if task not in crosswalk:
                            crosswalk[task]={}
                        #now cycle through the modules and variables
                        r=first_response.get((task, hitid, workerid))
                        for module in task_modules[task]:
                            if module not in crosswalk[task]:
                                crosswalk[task][module]={}
                            #now find questions for this module
                            mod=get_module(module)
                            for q in mod.questions:
                                if q.bonuspoints==0:
                                    continue
                                includedQuestionOrReachable=False
                                if q.varname not in crosswalk[task][module]:
                                    crosswalk[task][module][q.varname]={'possibleWorkers':set(),'primaryWorkers':{},'actualWorkers':{},'bonus':q.get_bonus()}
                                if r!=None:
                                    #find the correct module
                                    for qr in r:
                                        if qr['name']==module:
                                            if q.satisfies_condition(qr['responses']):
                                                for vr in qr['responses']:
                                                    if vr['varname']==q.varname:
                                                        crosswalk[task][module][q.varname]['actualWorkers'][workerid]=q.getBonusValue(vr['response'])
                                                        crosswalk[task][module][q.varname]['primaryWorkers'][workerid]=q.getBonusValue(vr['response'])
                                            includedQuestionOrReachable=q.satisfies_condition(qr['responses'],moduleVarnameValuetype[module])
                                else:
                                    includedQuestionOrReachable=True
                                if includedQuestionOrReachable:
                                    crosswalk[task][module][q.varname]['possibleWorkers'].add(workerid)
        #map isomorphic modules and tasks
        for task in crosswalk:
            #cycle through all the isomorphic tasks
            if task in isoTasks:
                for isotask in isoTasks[task]:
                    if isotask in crosswalk:
                        for m in crosswalk[isotask]:
                            for mappedM in isoModules[m]:
                                if mappedM in crosswalk[task]:
                                    for q in crosswalk[isotask][m]:
                                        if q in crosswalk[task][mappedM]:
                                            for workerid in crosswalk[isotask][m][q]["possibleWorkers"]:
                                                crosswalk[task][mappedM][q]["possibleWorkers"].add(workerid)
                                            for workerid in crosswalk[isotask][m][q]["actualWorkers"]:
                                                crosswalk[task][mappedM][q]["actualWorkers"][workerid]=crosswalk[isotask][m][q]["actualWorkers"][workerid]
                                    break
        return crosswalk

    def sanitize_response(self, taskid, response, task_controller, module_controller):
        task = task_controller.get_task_by_id(taskid)

        cleaned_responses = []
        for m in response :
            module = module_controller.get_by_name(m['name'])
            cleaned_responses.append(module.sanitize_response(m))
        return cleaned_responses

    def validate(self, taskid, response, task_controller, module_controller) :
        task = task_controller.get_task_by_id(taskid)
        if task is None or not isinstance(response, list) :
            return False
        for m in response :
            if not isinstance(m, dict) or not isinstance(m.get('name'), str) or not isinstance(m.get('responses'), list) :
                return False
            if not all(isinstance(r, dict) for r in m['responses']) :
                return False

        received_modules = set(m['name'] for m in response)
        required_modules = set(task.modules)
        if received_modules != required_modules :
            return False

        for m in response :
            module = module_controller.get_by_name(m['name'])
            if not module.validate(m) :
                return False
        return True
