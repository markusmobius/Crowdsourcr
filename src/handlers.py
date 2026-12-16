import tornado.auth
import tornado.escape
import tornado.web
import calendar
import email.utils
import functools
import hmac
import inspect
import os
import secrets
import Settings
import json
import helpers
import csv
import io
import app_config
from io import BytesIO
from zipfile import ZipFile
from helpers import CountryTools, Status, utcnow
import jsonpickle

WORKER_ID_MAX_LENGTH = 128
MTURK_EDITABLE_FIELDS = ('hitpayment', 'bonus', 'title', 'description', 'keywords', 'lifetime',
                         'locales', 'pcapproved', 'mincompleted', 'customQualification',
                         'customQualificationMinScore', 'invalidReplacementIntervalSeconds')


def set_security_headers(handler):
    handler.set_header('X-Content-Type-Options', 'nosniff')
    handler.set_header('X-Frame-Options', 'SAMEORIGIN')
    handler.set_header('Referrer-Policy', 'same-origin')


def request_protocol(request):
    """Protocol of the original client request, honoring reverse proxy headers."""
    proto = (request.headers.get('X-Forwarded-Proto') or request.headers.get('X-Scheme') or request.protocol).lower()
    return proto if proto in ('http', 'https') else 'http'


class SecureStaticFileHandler(tornado.web.StaticFileHandler):
    def set_default_headers(self):
        set_security_headers(self)

    def set_extra_headers(self, path):
        # Pages reference versioned scripts, so browsers must revalidate them to pick up new versions.
        if path.endswith('.html') or path == '':
            self.set_header('Cache-Control', 'no-cache')

    def prepare(self):
        # Pages are static, so make sure the XSRF cookie exists before their scripts POST.
        self.xsrf_token


class BaseHandler(tornado.web.RequestHandler):

    def set_default_headers(self):
        set_security_headers(self)

    @property
    def logging(self) :
        return self.application.logging
    @property
    def db(self) :
        return self.application.db
    @property
    def currentstatus_controller(self):
        return self.application.currentstatus_controller
    @property
    def ctype_controller(self):
        return self.application.ctype_controller
    @property
    def ctask_controller(self):
        return self.application.ctask_controller
    @property
    def admin_controller(self) :
        return self.application.admin_controller
    @property
    def chit_controller(self):
        return self.application.chit_controller
    @property
    def set_controller(self):
        return self.application.set_controller
    @property
    def cdocument_controller(self):
        return self.application.cdocument_controller
    @property
    def xmltask_controller(self):
        return self.application.xmltask_controller
    @property
    def cresponse_controller(self):
        return self.application.cresponse_controller
    @property
    def mturkconnection_controller(self):
        return self.application.mturkconnection_controller
    @property
    def event_controller(self):
        return self.application.event_controller
    @property
    def request_protocol(self):
        return request_protocol(self.request)
    @property
    def main_hit_url(self) :
        return self.request_protocol + "://" + self.request.host + "/HIT"

    def set_session_cookie(self, name, value, **kwargs):
        self.set_signed_cookie(name, value, httponly=True, samesite='Lax',
                               secure=self.request_protocol == 'https', **kwargs)
    def get_session_cookie(self, name):
        return tornado.escape.to_unicode(self.get_signed_cookie(name))

    @property
    def admin_email(self):
        """Email from the signed admin cookie (not yet checked against the admin list)."""
        return self.get_session_cookie('admin_email')
    def current_admin_email(self):
        """Email of the logged-in admin, or None if the user is not (or no longer) an admin."""
        email = self.admin_email
        if email and self.admin_controller.get_by_email(email):
            return email
        return None
    def is_super_admin(self):
        email = self.admin_email
        return bool(email) and email in app_config.superadmins
    def return_json(self, data):
        self.set_header('Content-Type', 'application/json')
        self.finish(json.dumps(data, indent = 4, sort_keys = True))
    def forbidden(self):
        self.set_status(403)
        self.return_json({'authed' : False, 'error' : 'unauthorized'})


def _require(check):
    def decorator(method):
        @functools.wraps(method)
        async def wrapper(self, *args, **kwargs):
            if not check(self):
                self.forbidden()
                return
            result = method(self, *args, **kwargs)
            if inspect.isawaitable(result):
                await result
        return wrapper
    return decorator

admin_required = _require(lambda handler: handler.current_admin_email())
superadmin_required = _require(lambda handler: handler.is_super_admin())


class NotFoundHandler(BaseHandler):
    def prepare(self):
        self.set_status(404)
        with open(os.path.join(Settings.STATIC_PATH, '404.html'), 'rb') as f:
            self.finish(f.read())

class CTypeViewHandler(BaseHandler):
    @admin_required
    def get(self, type_name):
        ctype = self.ctype_controller.get_by_name(type_name)
        if ctype is None:
            raise tornado.web.HTTPError(404)
        self.return_json(ctype.to_dict())

class AdminCreateHandler(BaseHandler) :
    @superadmin_required
    def post(self):
        admin = self.admin_controller.create(json.loads(self.get_argument("data", "{}")))
        self.return_json(admin.to_dict())

class AdminRemoveHandler(BaseHandler) :
    @superadmin_required
    def post(self):
        self.admin_controller.remove(json.loads(self.get_argument("data", "{}")))
        self.return_json({"success" : True})

class AdminAllHandler(BaseHandler) :
    @superadmin_required
    def get(self):
        self.return_json(self.admin_controller.get_emails())

class GoogleLoginHandler(BaseHandler, tornado.auth.GoogleOAuth2Mixin):
    async def get(self):
        redirect_uri = self.request_protocol + "://" + self.request.host + self.application.settings['login_url']
        if self.get_argument('code', False):
            expected_state = self.get_session_cookie('oauth_state')
            self.clear_cookie('oauth_state')
            if not expected_state or not hmac.compare_digest(expected_state, self.get_argument('state', '')):
                raise tornado.web.HTTPError(403, "Invalid OAuth state")
            access = await self.get_authenticated_user(
                redirect_uri=redirect_uri,
                code=self.get_argument('code'))
            user = await self.oauth2_request("https://www.googleapis.com/oauth2/v1/userinfo", access_token=access["access_token"])
            email = user.get('email')
            if email and user.get('verified_email') and self.admin_controller.get_by_email(email):
                self.set_session_cookie('admin_email', email)
                self.set_session_cookie('admin_name', user.get('name') or email)
            self.redirect('/admin/')
        else:
            state = secrets.token_urlsafe(32)
            self.set_session_cookie('oauth_state', state, expires_days=None)
            self.authorize_redirect(
                redirect_uri=redirect_uri,
                client_id=app_config.google['client_id'],
                scope=['profile', 'email'],
                response_type='code',
                extra_params={'prompt': 'select_account', 'state': state})

class LogoutHandler(BaseHandler) :
    def get(self):
        self.clear_cookie('admin_email')
        self.clear_cookie('admin_name')
        self.redirect('/admin/')

class XMLUploadHandler(BaseHandler):
    @admin_required
    def post(self):
        if 'file' not in self.request.files :
            self.return_json({'error' : "Error: No file selected."})
            return
        try :
            upload = self.request.files['file'][0]
            uploadedFilename = upload['filename']
            xmltask = self.xmltask_controller.xml_process(BytesIO(upload['body']))
            if len(list(xmltask.get_modules()))==0:
                self.return_json({'error' : "Error: Survey has no modules."})
                return
            if len(list(xmltask.get_tasks()))==0:
                self.return_json({'error' : "Error: Survey has no tasks."})
                return
            if len(list(xmltask.get_hits()))==0:
                self.return_json({'error' : "Error: Survey has no cHits."})
                return
            if len(list(xmltask.docs.items()))==0:
                self.return_json({'error' : "Error: Survey has no docs."})
                return
            self.xmltask_controller.dropDB()
            self.event_controller.add_event("Uploaded: " + uploadedFilename)
            #keep a list of isomorphic modules and tasks
            isoModules=dict()
            isoTasks=dict()
            isoTaskModules=dict()
            for module in xmltask.get_modules():
                if "isomorphicModule" in module:
                    if module["isomorphicModule"]!=None:
                        m1=module["name"]
                        m2=module["isomorphicModule"]
                        if m1 not in isoModules:
                            isoModules[m1]=set()
                        if m2 not in isoModules:
                            isoModules[m2]=set()
                        isoModules[m1].add(m2)
                        isoModules[m2].add(m1)
                self.ctype_controller.create(module)
            for task in xmltask.get_tasks():
                if "isomorphicTask" in task:
                    if task["isomorphicTask"]!=None:
                        isoTasks[task["taskid"]]=task["isomorphicTask"]
                isoTaskModules[task["taskid"]]=task["modules"]
                self.ctask_controller.create(task)
            for hit in xmltask.get_hits():
                self.chit_controller.create(hit)
            for sset in xmltask.get_sets():
                self.set_controller.create(sset)
            for name, doc in xmltask.docs.items():
                self.cdocument_controller.create(name, doc)
            #now check if isomorphic tasks make sense
            for taskid in isoTaskModules:
                if taskid in isoTasks:
                    mappedTaskId=isoTasks[taskid]
                    if len(isoTaskModules[taskid])!=len(isoTaskModules[mappedTaskId]):
                        raise Exception("task "+taskid+ " is not isomorphic to task "+mappedTaskId+" : different module count")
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
                            raise Exception("task "+taskid+ " is not isomorphic to task "+mappedTaskId+" : module "+m1+" is not isomorphic with module "+m2)
            self.return_json({'success' : True})
        except Exception as x :
            self.logging.exception("XML upload failed")
            self.return_json({'error' : type(x).__name__ + ": " + str(x)})

class DocumentViewHandler(BaseHandler):
    def get(self, name):
        try :
            self.finish(self.cdocument_controller.get_document_by_name(name))
        except :
            raise tornado.web.HTTPError(404)

class RecruitingBeginHandler(BaseHandler):
    @admin_required
    async def post(self):
        admin_email = self.current_admin_email()
        max_assignments = self.chit_controller.get_agg_hit_info()['num_hits']
        self.event_controller.add_event(admin_email + " began run")
        await self.mturkconnection_controller.begin_run_async(email=admin_email,
                                                  max_assignments=max_assignments,
                                                  url=self.main_hit_url,
                                                  environment=self.settings['environment'])
        self.finish()

class RecruitingEndHandler(BaseHandler):
    @admin_required
    async def post(self):
        admin_email = self.current_admin_email()
        tkconn = self.mturkconnection_controller.get_by_email(admin_email, environment=self.settings['environment'])
        if tkconn :
            if tkconn.hit_id:
                self.event_controller.add_event(admin_email + " ending run " + tkconn.hit_id)
            else:
                self.event_controller.add_event(admin_email + " ending run")
            #create crosswalk: module/varname/valuetype
            moduleVarnameValuetype=self.ctype_controller.getModuleVarnameValuetype()
            #find isoTasks
            isoTasks=self.ctask_controller.getIsoTasks()
            #find isoModules
            isoModules=self.ctype_controller.getIsoModules()
            #create crosswalk: task/module/variable/workers
            bonusDetails=self.cresponse_controller.getBonusDetails(moduleVarnameValuetype,isoTasks,isoModules)
            #worker/possible bonus points
            possible_bonus_points = self.chit_controller.getMaxBonusPoints()
            #now calculate raw bonus points
            worker_bonus_info =  helpers.calculate_worker_bonus_info(possible_bonus_points, bonusDetails, moduleVarnameValuetype)
            self.db.bonus_info.drop()
            for wid, info in worker_bonus_info.items() :
                self.db.bonus_info.insert_one({'workerid' : wid,
                                               'percent' : info['pct'],
                                               'explanation' : info['exp'],
                                               'possible' : info['poss'],
                                               'earned' : info['earn'],
                                               'rawpct' : info['rawpct'],
                                               'best' : info['best']})
            # if the following is set to True crowdsourcer will normalize the
            # bonus of the best performer for 100% and scale up all other
            # bonuses proportionally
            grade_on_a_curve = False
            if grade_on_a_curve:
                bonus_pct = 'pct'
            else:
                bonus_pct = 'rawpct'
            worker_bonus_percent = { wid : info[bonus_pct]
                                     for wid, info in worker_bonus_info.items() }
            await self.mturkconnection_controller.end_run_async(email=admin_email,
                                                    bonus=worker_bonus_percent,
                                                    environment=self.settings['environment'])
            self.event_controller.add_event("Run ended")
            self.finish()

class BonusInfoHandler(BaseHandler) :
    ''' Quick hack put together to serve bonus info. '''
    @admin_required
    def get(self) :
        self.set_header ('Content-Disposition', 'attachment; filename=bonusinfo.json')
        bi = self.db.bonus_info.find()
        pb = self.db.paid_bonus.find()
        resp = {d['workerid'] :
                {'percent' : d['percent'],
                 'explanation' : d['explanation'],
                 'possible' : d['possible'],
                 'earned' : d['earned'],
                 'raw percent' : d['rawpct'],
                 'best percent' : d['best'],
                 'paid on mturk' : False,
                 'payment info' : {}}
                for d in bi}
        total_workers = 0
        total_bonuses = 0
        connection_info = self.db.mturkconnections.find_one({}) or {}
        for d in pb :
            total_workers += 1
            total_bonuses += d['amount']
            wrk_info = resp.setdefault(d['workerid'], {})
            wrk_info['paid on mturk'] = True
            wrk_info['payment info'] = {'percent' : d['percent'],
                                        'amount' : d['amount'],
                                        'assignmentid' : d['assignmentid']}

        hitpayment = connection_info.get('hitpayment', 0)
        resp['Payment summary'] = {'Title': connection_info.get('title'),
                                    'HITID': connection_info.get('hitid'),
                                    'HIT Payment': hitpayment,
                                    'Bonus Payment': connection_info.get('bonus'),
                                    'Workers paid': total_workers,
                                    'Total task payments:': total_workers * hitpayment,
                                    'Total bonus payments:': total_bonuses,
                                    'Total overall payments:': total_bonuses + total_workers * hitpayment}
        self.return_json(resp)

class RecruitingInfoHandler(BaseHandler):
    @admin_required
    def post(self):
        admin_email = self.current_admin_email()
        errorList=[]
        if admin_email:
            submitted_info = json.loads(self.get_argument('data', '{}'))
            missing = [f for f in MTURK_EDITABLE_FIELDS if f not in submitted_info]
            if missing:
                self.finish({"errors" : ["Missing fields: " + ", ".join(missing)]})
                return
            recruiting_info = {f : submitted_info[f] for f in MTURK_EDITABLE_FIELDS}
            recruiting_info['email'] = admin_email
            recruiting_info['environment'] = self.settings['environment']
            for field, label in (('hitpayment', 'Payment per cHIT'), ('bonus', 'Bonus payment')):
                try:
                    amount = float(recruiting_info[field])
                    if not 0 <= amount < 1000:
                        errorList.append(label + " has to be a non-negative amount.")
                except (TypeError, ValueError):
                    errorList.append(label + " has to be a number.")
            #check locales
            ct=CountryTools()
            locales_check=ct.checkList(recruiting_info['locales'])
            if locales_check!=None:
                errorList.append(locales_check)
            try:
                lt=int(recruiting_info['lifetime'])
                if lt<2*3600:
                    errorList.append("HIT lifetime has to be at least 2 hours.")
            except ValueError:
                errorList.append("HIT lifetime has to be an integer number of seconds.")
            try:
                pc=int(recruiting_info['pcapproved'])
                if pc<0 or pc>100:
                    errorList.append("Workers min. percent approved has to be an integer between 0 and 100.")
            except ValueError:
                errorList.append("Workers min. percent approved has to be an integer between 0 and 100.")
            try:
                mincompleted=int(recruiting_info['mincompleted'])
                if mincompleted<0:
                    errorList.append("Workers min. completed HITs has to be a non-negative integer.")
            except ValueError:
                errorList.append("Workers min. completed HITs has to be a non-negative integer.")
            if recruiting_info['customQualification'].strip()!=recruiting_info['customQualification']:
                errorList.append("Custom qualification cannot contain white space.")
            try:
                customQualificationMinScore=int(recruiting_info['customQualificationMinScore'])
                if customQualificationMinScore<0 or customQualificationMinScore>100:
                    errorList.append("Minimum custom qualification score has to be an integer between 0 and 100.")
            except ValueError:
                errorList.append("Minimum custom qualification score has to be an integer between 0 and 100.")
            try:
                invalidReplacementIntervalSeconds=int(recruiting_info['invalidReplacementIntervalSeconds'])
                if invalidReplacementIntervalSeconds<0:
                    errorList.append("Interval in seconds for replacing invalid assignments has to be positive.")
            except ValueError:
                errorList.append("Interval in seconds for replacing invalid assignments has to a non-negative integer.")
            if len(errorList)==0:
                mtconn = self.mturkconnection_controller.create(recruiting_info)
        if len(errorList)==0:
            self.finish()
        else:
            self.finish({"errors":errorList})

class AdminInfoHandler(BaseHandler):
    async def get(self):
        admin_email = self.admin_email
        if not admin_email:
            self.return_json({'authed' : False, 'reason' : 'no_login'})
        elif not self.admin_controller.get_by_email(admin_email):
            self.return_json({'authed' : False, 'reason' : 'not_admin'})
        else :
            turk_conn = self.mturkconnection_controller.get_by_email(email=admin_email,
                                                                     environment=self.settings['environment'])
            turk_info = False
            turk_balance = False
            hit_info = self.chit_controller.get_agg_hit_info()
            hit_info = self.cresponse_controller.append_completed_task_info(**hit_info)
            if turk_conn:
                balance = await turk_conn.get_balance_async()
                turk_balance = str(balance or '')
                turk_info = turk_conn.serialize()
                self._send_json(hit_info, turk_info, turk_balance)
            else :
                self._send_json(hit_info, turk_info, turk_balance)
    def _send_json(self, hit_info, turk_info, turk_balance) :
        completed_hits = self.chit_controller.get_completed_hits()
        outstanding_hits = self.currentstatus_controller.outstanding_hits()
        self.return_json({'authed' : True,
                          'environment' : self.settings['environment'],
                          'email' : self.admin_email,
                          'full_name' : self.get_session_cookie('admin_name'),
                          'superadmin' : self.is_super_admin(),
                          'hitinfo' : hit_info,
                          'hitstatus' : {'outstanding' : outstanding_hits,
                                         'completed' : completed_hits},
                          'events' : [{'date' : email.utils.formatdate(calendar.timegm(e['date'].utctimetuple()),
                                                                       usegmt=True),
                                       'event' : e['event']}
                                      for e in self.event_controller.get_events()[-8:]],
                          'turkinfo' : turk_info,
                          'turkbalance' : turk_balance})

class AdminHitInfoHandler(BaseHandler):
    @admin_required
    def get(self, id=None) :
        if id == None :
            ids = self.chit_controller.get_chit_ids()
            self.return_json({'ids' : ids})
        else :
            chit = self.chit_controller.get_chit_by_id(id)
            if chit is None:
                raise tornado.web.HTTPError(404)
            self.return_json({'tasks' : chit.tasks})

class AdminTaskInfoHandler(BaseHandler):
    @admin_required
    def get(self, tid) :
        task = self.ctask_controller.get_task_by_id(tid)
        if task is None:
            raise tornado.web.HTTPError(404)
        modules = self.ctype_controller.get_by_names(task.modules)
        self.return_json({
            "task" : task.serialize(),
            "modules" : {name : module.to_dict() for name, module in modules.items()}
        })

def normalize_worker_id(workerid):
    workerid = (workerid or '').strip().upper()
    if not workerid or len(workerid) > WORKER_ID_MAX_LENGTH:
        return None
    return workerid

class WorkerLoginHandler(BaseHandler):
    def post(self):
        workerid = normalize_worker_id(self.get_argument('workerid', ''))
        if workerid:
            self.set_session_cookie('workerid', workerid)
        else:
            self.clear_cookie('workerid')
        self.finish()

class CHITViewHandler(BaseHandler):
    def post(self):
        forced = False
        workerid = self.get_session_cookie('workerid')
        if self.get_argument('force', False) : # for letting admin see a particular hit
            if not self.current_admin_email():
                self.forbidden()
                return
            forced = True
            hitid = self.get_argument('hitid', None)
            workerid = normalize_worker_id(self.get_argument('workerid', None))
            if workerid:
                self.set_session_cookie('workerid', workerid)
                self.currentstatus_controller.create_or_update(workerid=workerid,
                                                               hitid=hitid,
                                                               taskindex=0)
        if not workerid :
            if forced :
                self.return_json({'needs_login' : True, 'reforce' : True})
            elif self.chit_controller.get_next_chit_id() == None :
                self.return_json({'no_hits' : True})
            else:
                self.return_json({'needs_login' : True})
        else :
            existing_status = self.currentstatus_controller.get_current_status(workerid)
            chit = self.chit_controller.get_chit_by_id(existing_status['hitid']) if existing_status != None else None
            if chit:
                taskindex = existing_status['taskindex']
                hitid = existing_status['hitid']
                if taskindex >= len(chit.tasks):
                    self.clear_cookie('workerid')
                    #we reached the of the survey: check validity
                    validSurvey=True
                    if chit.validCondition!=None:
                        condition=jsonpickle.decode(chit.validCondition)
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
                                    docs = self.db.cresponses.find({"$and":[{'workerid' : workerid},{'hitid' : chit.hitid},{'taskid':frags[0]}]}).sort('submitted')
                                    lastDoc=None
                                    for d in docs:
                                        lastDoc=d
                                    if lastDoc!=None:
                                        response=lastDoc["response"]
                                        for module in response:
                                            if module["name"]==frags[1]:
                                                for q in module["responses"]:
                                                    if q["varname"]==frags[2] and ("response" in q):
                                                        allVariables[v]=q["response"]
                        allSets=dict()
                        for s in condition.setlist:
                            allSets[s]=self.set_controller.get_set_members(s)
                        if not has_error:
                            status=Status()
                            if not condition.check_conditions(allVariables, allSets, status):
                               validSurvey=False 
                    if validSurvey:
                        #survey is valid - mark responses with 1 (valid submission)
                        #print("VALID SURVEY")
                        self.db.cresponses.update_many({'hitid' : chit.hitid, 'workerid':workerid},{'$set' : {'submitStatus' : 1}})
                        completed_chit_info = self.chit_controller.add_completed_hit(chit=chit, worker_id=workerid)
                    else: 
                        #survey is invalid - mark responses with 2 (invalid submission)
                        #print("INVALID SURVEY")
                        self.db.cresponses.update_many({'hitid' : chit.hitid, 'workerid':workerid},{'$set' : {'submitStatus' : 2}})
                        completed_chit_info = self.chit_controller.add_completed_hit_validation_notpassed(chit=chit, worker_id=workerid)
                    self.currentstatus_controller.remove(workerid)
                    self.return_json({'completed_hit':True,
                                      'verify_code' : completed_chit_info['turk_verify_code']})
                else:
                    task = self.ctask_controller.get_task_by_id(chit.tasks[taskindex])
                    modules = self.ctype_controller.get_by_names(task.modules)
                    self.currentstatus_controller.create_or_update(workerid=workerid,
                                                                   hitid=hitid,
                                                                   taskindex = taskindex)
                    self.return_json({"task" : task.serialize(),
                                      "modules" : {name : module.to_dict() for name, module in modules.items()},
                                      "task_num" : taskindex,
                                      "num_tasks" : len(chit.tasks)})
            else:
                #check if this worker already had an invalid hit
                badWorkers=self.chit_controller.get_workers_with_completed_hits_validation_notpassed()
                if workerid in badWorkers:
                    self.logging.info('no next hit')
                    #self.clear_cookie('workerid')
                    self.return_json({'no_hits' : True})
                else:
                    completed_hits = self.cresponse_controller.get_hits_for_worker(workerid)
                    outstanding_hits = self.currentstatus_controller.outstanding_hits()
                    sh = self.db.workerpings.find().sort([('lastping',1)])
                    stale_hits = [s for s in sh if self.chit_controller.get_chit_by_id(s['hitid'])]
                    nexthit = self.chit_controller.get_next_chit_id(exclusions=completed_hits, workerid=workerid, outstanding_hits=outstanding_hits, stale_hits=stale_hits)
                    if nexthit == None :
                        self.logging.info('no next hit')
                        #self.clear_cookie('workerid')
                        self.return_json({'no_hits' : True,
                                      'unfinished_hits' : self.chit_controller.has_available_hits()})
                    else:
                        self.currentstatus_controller.create_or_update(workerid=workerid,
                                                                   hitid=nexthit,
                                                                   taskindex=0)
                        self.return_json({'reload_for_first_task':True})

class WorkerPingHandler(BaseHandler) :
    def post(self) :
        workerid = self.get_session_cookie('workerid')
        existing_status = self.currentstatus_controller.get_current_status(workerid)
        if existing_status :
            self.db.workerpings.replace_one({'hitid' : existing_status['hitid']},
                                            {'hitid' : existing_status['hitid'],
                                             'lastping' : utcnow()},
                                            upsert=True)
        self.finish()

# https://workersandbox.mturk.com/mturk/continue?hitId=2CQU98JHSTLB3ZGMPO0IRBJEK6HQEE
class CHITReturnHandler(BaseHandler):
    def get(self):
        workerid = self.get_session_cookie('workerid')
        if workerid :
            self.currentstatus_controller.remove(workerid)
        redir_subdomain = 'www' if self.settings['environment'] == 'production' else 'workersandbox'
        redir_url = 'https://%s.mturk.com/mturk/myhits' % redir_subdomain
        self.clear_cookie('workerid')
        self.redirect(redir_url)

class CResponseHandler(BaseHandler):
    def post(self):
        worker_id = self.get_session_cookie('workerid')
        existing_status = self.currentstatus_controller.get_current_status(worker_id)
        if not existing_status:
            if not worker_id :
                return self.return_json({'error' : True,
                                         'explanation' : 'no_cookies'})
            else :
                return self.return_json({'error' : True,
                                         'explanation' : 'not_logged_in'})
        else:
            try:
                response = json.loads(self.get_argument('data', '[]'))
            except ValueError:
                response = None

            hitid = existing_status['hitid']
            chit = self.chit_controller.get_chit_by_id(hitid)
            taskindex = existing_status['taskindex']
            if chit is None or taskindex >= len(chit.tasks) or response is None:
                return self.return_json({'error' : True,
                                         'explanation' : 'invalid_response'})
            taskid = chit.tasks[taskindex]

            valid = self.cresponse_controller.validate(taskid, response,
                                                       self.ctask_controller,
                                                       self.ctype_controller)
            if not valid :
                return self.return_json({'error' : True,
                                         'explanation' : 'invalid_response'})

            # sanitize the response
            response = self.cresponse_controller.sanitize_response(taskid, response,
                                                                   self.ctask_controller,
                                                                   self.ctype_controller)


            self.logging.info("%s submitted response for task_index %d on HIT %s" % (worker_id, taskindex, hitid))
            self.cresponse_controller.create({'submitted' : utcnow(),
                                              'response' : response,
                                              'workerid' : worker_id,
                                              'hitid' : chit.hitid,
                                              'submitStatus':0,
                                              'taskid' : taskid})
            #check if there is a taskcondition set
            skip=1
            while taskindex+skip<len(chit.taskconditions):
                oldSkip=skip
                if chit.taskconditions[taskindex+skip]!=None:
                    #let's check the condition
                    condition=jsonpickle.decode(chit.taskconditions[taskindex+skip])
                    allVariables=dict()
                    has_error=False
                    for v in condition.varlist:
                        if v=="$workerid":
                            allVariables["$workerid"]=worker_id
                        else:
                            frags=v.split('*')
                            if len(frags)!=3:
                                has_error=True
                            else:
                                docs = self.db.cresponses.find({"$and":[{'workerid' : worker_id},{'hitid' : chit.hitid},{'taskid':frags[0]}]}).sort('submitted')
                                lastDoc=None
                                for d in docs:
                                    lastDoc=d
                                if lastDoc!=None:
                                    response=lastDoc["response"]
                                    for module in response:
                                        if module["name"]==frags[1]:
                                            for q in module["responses"]:
                                                if q["varname"]==frags[2] and ("response" in q):
                                                    allVariables[v]=q["response"]

                    allSets=dict()
                    for s in condition.setlist:
                        allSets[s]=self.set_controller.get_set_members(s)
                    if has_error:
                        skip+=1
                    else:
                        status=Status()
                        if not condition.check_conditions(allVariables, allSets, status):
                            skip+=1
                if skip==oldSkip:
                   break
            self.currentstatus_controller.create_or_update(workerid=worker_id,
                                                           hitid=hitid,
                                                           taskindex=taskindex+skip)
            #check if reached the end of the HIT: in that case run the validation condition
            self.finish()

class CSVDownloadHandler(BaseHandler):
    @admin_required
    def get(self):
        """
        takes all completed hits and puts together two tab-separated files:
        - task_submission_times.tsv: contains timestamps at which tasks were submitted
        - question_responses.tsv: contains the responses to all questions
        """
        completed_workers = self.chit_controller.get_workers_with_completed_hits()
        completed_workers_invalid = self.chit_controller.get_workers_with_completed_hits_validation_notpassed()

        task_submission_times_output = io.StringIO()
        task_submission_times_csvwriter = csv.writer(task_submission_times_output, delimiter='\t')
        self.cresponse_controller.write_task_submission_times_to_csv(task_submission_times_csvwriter, completed_workers=completed_workers+completed_workers_invalid)

        question_responses_output = io.StringIO()
        question_responses_csvwriter = csv.writer(question_responses_output, delimiter='\t')
        self.cresponse_controller.write_question_responses_to_csv(question_responses_csvwriter, completed_workers=completed_workers)

        #add invalid submissions
        question_responses_invalid_output = io.StringIO()
        question_responses_invalid_csvwriter = csv.writer(question_responses_invalid_output, delimiter='\t')
        self.cresponse_controller.write_question_responses_to_csv(question_responses_invalid_csvwriter, completed_workers=completed_workers_invalid)

        
        zip_name = "data.zip"
        f = BytesIO()
        with ZipFile(f, "w") as zf:
            zf.writestr('task_submission_times.tsv', task_submission_times_output.getvalue())
            zf.writestr('question_responses.tsv', question_responses_output.getvalue())
            zf.writestr('question_responses_invalid_surveys.tsv', question_responses_invalid_output.getvalue())

        self.set_header('Content-Type', 'application/zip')
        self.set_header("Content-Disposition", "attachment; filename={}".format(zip_name))

        self.finish(f.getvalue())
