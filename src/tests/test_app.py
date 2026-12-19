import datetime
import io
import json
import os
import tempfile
import threading
import urllib.parse
import zipfile
from http.cookies import SimpleCookie

import tornado.testing
import tornado.web
from sqlalchemy import func, select

import app_config
import check_xml
import database
import export_xml
import import_mongo
from app import Application
from controllers import CHITController
from database import Database
from helpers import utcnow

SURVEY_XML = b"""<xml>
  <modules>
    <module>
      <header>About the page</header>
      <name>about</name>
      <questions>
        <question>
          <varname>summary</varname>
          <questiontext>Summarize the page.</questiontext>
          <valuetype>text</valuetype>
        </question>
        <question>
          <varname>link</varname>
          <questiontext>Link to the source.</questiontext>
          <valuetype>url</valuetype>
        </question>
      </questions>
    </module>
  </modules>
  <tasks>
    <task><content>doc1</content><taskid>t1</taskid><modules>about</modules></task>
  </tasks>
  <hits>
    <hit><hitid>h1</hitid><tasks>t1</tasks></hit>
  </hits>
  <documents>
    <document><name>doc1</name><content>&lt;p&gt;Hello&lt;/p&gt;</content></document>
  </documents>
</xml>"""


class CrowdsourcrTestCase(tornado.testing.AsyncHTTPTestCase):
    def get_app(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, 'test.sqlite3')
        self.db = Database('sqlite:///' + self.db_path)
        self.cookies = {}
        return Application(db=self.db)

    def tearDown(self):
        super().tearDown()
        self.db.dispose()
        self.tmp.cleanup()

    def insert(self, table, **values):
        with self.db.write() as conn:
            conn.execute(table.insert().values(**values))

    def count(self, table, *criteria):
        with self.db.read() as conn:
            return conn.scalar(select(func.count()).select_from(table).where(*criteria))

    def login_admin(self, email='super@example.com'):
        signed = tornado.web.create_signed_value(app_config.cookie_secret, 'admin_email', email)
        self.cookies['admin_email'] = signed.decode()

    def request(self, method, path, data=None, body=None, headers=None, xsrf=True):
        headers = dict(headers or {})
        if method == 'POST' and xsrf:
            if '_xsrf' not in self.cookies:
                self.request('GET', '/HIT/')
            headers['X-XSRFToken'] = self.cookies['_xsrf']
        if data is not None:
            body = urllib.parse.urlencode(data)
        if method == 'POST' and body is None:
            body = ''
        if self.cookies:
            headers['Cookie'] = '; '.join('%s=%s' % kv for kv in self.cookies.items())
        response = self.fetch(path, method=method, body=body, headers=headers, follow_redirects=False)
        for header in response.headers.get_list('Set-Cookie'):
            for name, morsel in SimpleCookie(header).items():
                if morsel.value:
                    self.cookies[name] = morsel.value
                else:
                    self.cookies.pop(name, None)
        return response

    def upload_survey(self, xml=SURVEY_XML):
        boundary = 'testboundary'
        body = (b'--' + boundary.encode() + b'\r\n'
                b'Content-Disposition: form-data; name="file"; filename="survey.xml"\r\n'
                b'Content-Type: text/xml\r\n\r\n' + xml + b'\r\n--' + boundary.encode() + b'--\r\n')
        return self.request('POST', '/admin/xmlupload/', body=body,
                            headers={'Content-Type' : 'multipart/form-data; boundary=' + boundary})

    def test_admin_endpoints_reject_anonymous_users(self):
        self.insert(database.hits, hitid='existing', tasks=[], taskconditions=[])
        for path in ('/admin/download/', '/admin/bonusinfo/', '/admin/hits/', '/admin/tasks/t1', '/types/view/about'):
            self.assertEqual(self.request('GET', path).code, 403, path)
        self.assertEqual(self.upload_survey().code, 403)
        self.assertEqual(self.request('POST', '/admin/recruit/begin/').code, 403)
        self.assertEqual(self.count(database.hits, database.hits.c.hitid == 'existing'), 1)

    def test_superadmin_endpoints_reject_regular_admins(self):
        self.insert(database.admins, email='admin@example.com')
        self.login_admin('admin@example.com')
        self.assertEqual(self.request('GET', '/admin/hits/').code, 200)
        self.assertEqual(self.request('POST', '/admin/new/', data={'data' : json.dumps({'email' : 'x@example.com'})}).code, 403)
        self.assertEqual(self.count(database.admins, database.admins.c.email == 'x@example.com'), 0)

    def test_post_without_xsrf_token_is_rejected(self):
        response = self.request('POST', '/worker/login/', data={'workerid' : 'W1'}, xsrf=False)
        self.assertEqual(response.code, 403)
        self.assertNotIn('workerid', self.cookies)

    def test_forced_hit_view_requires_admin(self):
        response = self.request('POST', '/HIT/view/', data={'force' : 'true', 'hitid' : 'h1', 'workerid' : 'VICTIM'})
        self.assertEqual(response.code, 403)
        self.assertNotIn('workerid', self.cookies)
        self.assertEqual(self.count(database.current_status, database.current_status.c.workerid == 'VICTIM'), 0)

    def test_admin_info_without_login(self):
        response = self.request('GET', '/admin/info/')
        self.assertEqual(response.code, 200)
        self.assertEqual(json.loads(response.body), {'authed' : False, 'reason' : 'no_login'})

    def test_worker_cookie_is_httponly(self):
        self.request('POST', '/worker/login/', data={'workerid' : 'w1'})
        set_cookie = self.request('POST', '/worker/login/', data={'workerid' : 'w1'}).headers['Set-Cookie']
        self.assertIn('HttpOnly', set_cookie)
        self.assertIn('SameSite=Lax', set_cookie)

    def test_convert_pending_to_extra_moves_only_expired_entries_once(self):
        now = utcnow()
        controller = self._app.chit_controller
        self.insert(database.mturk_connection, id=1, settings={'invalidReplacementIntervalSeconds' : 600})
        controller.create({'hitid' : 'h', 'tasks' : [], 'pending_extra_assignments' : [now - datetime.timedelta(hours=1), now]})
        self.assertEqual(controller.convert_pending_to_extra(), 1)
        self.assertEqual(controller.convert_pending_to_extra(), 0)
        chit = controller.get_chit_by_id('h')
        self.assertEqual((chit.num_pending_extra_assignments, chit.num_extra_assignments, chit.pending_extra_assignments), (1, 1, [now]))

    def test_next_hit_follows_upload_order_and_exclusions(self):
        controller = self._app.chit_controller
        for hitid, exclusions in (('b', []), ('a', ['b']), ('c', [])):
            controller.create({'hitid' : hitid, 'tasks' : ['t'], 'exclusions' : exclusions})
        self.assertEqual(controller.get_next_chit_id(), 'b')
        self.assertEqual(controller.get_next_chit_id(outstanding_hits=['b']), 'a')
        self.assertEqual(controller.get_next_chit_id(exclusions=['b'], outstanding_hits=['b']), 'c')
        controller.add_completed_hit(chit=controller.get_chit_by_id('b'), worker_id='W1')
        self.assertEqual(controller.get_next_chit_id(), 'a')
        stale = [{'hitid' : 'a', 'lastping' : utcnow() - datetime.timedelta(minutes=5)}]
        self.assertEqual(controller.get_next_chit_id(outstanding_hits=['a', 'c'], stale_hits=stale), 'a')

    def test_secret_code_matches_only_valid_completions(self):
        controller = self._app.chit_controller
        controller.create({'hitid' : 'h', 'tasks' : ['t']})
        chit = controller.get_chit_by_id('h')
        code = controller.add_completed_hit(chit=chit, worker_id='W1')['turk_verify_code']
        bad_code = controller.add_completed_hit_validation_notpassed(chit=chit, worker_id='W2')['turk_verify_code']
        self.assertTrue(CHITController.secret_code_matches(db=self.db, worker_id='W1', secret_code=code))
        self.assertFalse(CHITController.secret_code_matches(db=self.db, worker_id='W1', secret_code=bad_code))
        self.assertFalse(CHITController.secret_code_matches(db=self.db, worker_id='W2', secret_code=bad_code))

    def test_survey_upload_worker_flow_and_download(self):
        self.login_admin()
        response = self.upload_survey()
        self.assertEqual(json.loads(response.body), {'success' : True})

        info = json.loads(self.request('GET', '/admin/info/').body)
        self.assertTrue(info['authed'])
        self.assertEqual(info['hitinfo']['num_hits'], 1)
        self.assertEqual(info['hitinfo']['num_tasks'], 1)
        self.assertEqual(info['hitinfo']['num_completed_hits'], 0)

        self.request('POST', '/worker/login/', data={'workerid' : 'worker1'})
        self.assertEqual(json.loads(self.request('POST', '/HIT/view/').body), {'reload_for_first_task' : True})
        task = json.loads(self.request('POST', '/HIT/view/').body)
        self.assertEqual(task['task']['taskid'], 't1')

        bad = [{'name' : 'about', 'responses' : [{'varname' : 'summary', 'response' : 'x'},
                                                  {'varname' : 'link', 'response' : 'not a url'}]}]
        result = json.loads(self.request('POST', '/HIT/submit/', data={'data' : json.dumps(bad)}).body)
        self.assertEqual(result['explanation'], 'invalid_response')

        good = [{'name' : 'about', 'responses' : [{'varname' : 'summary', 'response' : '  caf\u00e9 page '},
                                                   {'varname' : 'link', 'response' : 'https://www.Example.com/a/'}]}]
        self.assertEqual(self.request('POST', '/HIT/submit/', data={'data' : json.dumps(good)}).code, 200)
        done = json.loads(self.request('POST', '/HIT/view/').body)
        self.assertTrue(done['completed_hit'])
        self.assertEqual(len(done['verify_code']), 16)

        info = json.loads(self.request('GET', '/admin/info/').body)
        self.assertEqual(info['hitinfo']['num_completed_hits'], 1)

        download = self.request('GET', '/admin/download/')
        self.assertEqual(download.code, 200)
        with zipfile.ZipFile(io.BytesIO(download.body)) as zf:
            rows = zf.read('question_responses.tsv').decode('utf8').splitlines()
        self.assertIn('h1\tt1\tWORKER1\tabout\tsummary\tcaf\u00e9 page', rows)
        self.assertIn('h1\tt1\tWORKER1\tabout\tlink\texample.com/a', rows)

        # uploading a new survey clears worker data but keeps the event log
        self.assertEqual(json.loads(self.upload_survey().body), {'success' : True})
        info = json.loads(self.request('GET', '/admin/info/').body)
        self.assertEqual((info['hitinfo']['num_hits'], info['hitinfo']['num_completed_hits'], info['hitinfo']['num_completed_tasks']), (1, 0, 0))
        self.assertEqual([e['event'] for e in info['events']], ['Uploaded: survey.xml', 'Uploaded: survey.xml'])

    def test_import_of_survey_from_old_mongodb_version(self):
        class ObjectId(object):
            def __init__(self, when):
                self.generation_time = when.replace(tzinfo=datetime.timezone.utc)
        when = datetime.datetime(2020, 5, 1, 12, 0)
        question = {'varname' : 'summary', 'questiontext' : 'Summarize.', 'valuetype' : 'text', 'bonus' : None,
                    'condition' : None, 'helptext' : None, 'options' : {}, 'content' : [], 'oldfield' : 1}
        # documents as stored before 2021, without the fields added since then
        legacy = {
            'admin' : [{'email' : 'admin@example.com'}],
            'ctypes' : [{'_id' : ObjectId(when), 'name' : 'about', 'header' : 'About', 'questions' : [question]}],
            'ctasks' : [{'taskid' : 't1', 'content' : '<p>Hello</p>', 'modules' : ['about']}],
            'chits' : [{'hitid' : 'h1', 'tasks' : ['t1'], 'exclusions' : [], 'num_completed_hits' : 1,
                        'completed_hits' : [{'worker_id' : 'W1', 'turk_verify_code' : 'abcd'}]},
                       {'hitid' : 'h2', 'tasks' : ['t1'], 'exclusions' : ['h1'], 'completed_hits' : []}],
            'cresponses' : [{'hitid' : 'h1', 'taskid' : 't1', 'workerid' : 'W1', 'submitted' : when,
                             'response' : [{'name' : 'about', 'responses' : [{'varname' : 'summary', 'response' : 'hello'}]}]}],
            'events' : [{'_id' : ObjectId(when), 'event' : 'Uploaded: old.xml'}],
            'mturkconnections' : [{'title' : 'Old run', 'hitpayment' : 0.5, 'bonus' : 1.0, 'hitid' : 'OLDHIT'}],
            'paid_bonus' : [{'workerid' : 'W1', 'percent' : 0.5, 'amount' : 0.5, 'assignmentid' : 'A1'}],
        }
        counts, report = import_mongo.import_survey(legacy, self.db)
        self.assertEqual((counts['hits'], counts['responses'], counts['completed_hits']), (2, 1, 1))
        self.assertFalse([line for line in report.lines() if line.startswith('PROBLEM')])
        self.assertIn('modules: dropped unknown question field \'oldfield\'', report.lines())

        self.login_admin()
        info = json.loads(self.request('GET', '/admin/info/').body)
        self.assertEqual((info['hitinfo']['num_hits'], info['hitinfo']['num_completed_hits'], info['hitinfo']['num_completed_tasks']), (2, 1, 1))
        self.assertEqual([e['event'] for e in info['events']], ['Uploaded: old.xml'])
        self.assertEqual(self.request('GET', '/admin/tasks/t1').code, 200)
        with zipfile.ZipFile(io.BytesIO(self.request('GET', '/admin/download/').body)) as zf:
            self.assertIn('h1\tt1\tW1\tabout\tsummary\thello', zf.read('question_responses.tsv').decode('utf8').splitlines())
        bonus = json.loads(self.request('GET', '/admin/bonusinfo/').body)
        self.assertTrue(bonus['W1']['paid on mturk'])
        self.assertEqual(bonus['Payment summary']['Title'], 'Old run')
        self.assertEqual(self._app.chit_controller.get_next_chit_id(), 'h2')
        self.assertTrue(CHITController.secret_code_matches(db=self.db, worker_id='W1', secret_code='abcd'))
        with self.assertRaises(RuntimeError):
            import_mongo.import_survey(legacy, self.db)

    def test_exported_xml_recreates_the_uploaded_survey(self):
        self.login_admin()
        examples = os.path.join(os.path.dirname(__file__), '..', '..', 'examples')
        for example in ('other examples/elaborate_conditional_tasks.xml', 'instructional examples/8_questions_with_validation.xml',
                        'instructional examples/9_iterator_example.xml'):
            with open(os.path.join(examples, example), 'rb') as f:
                self.assertEqual(json.loads(self.upload_survey(f.read()).body), {'success' : True}, example)
            exported = os.path.join(self.tmp.name, 'exported.xml')
            self.assertEqual(export_xml.export(self.db_path, exported), [], example)
            with open(exported, 'rb') as f:
                exported_xml = f.read()
            # uploading the exported file gives the same survey again
            self.assertEqual(json.loads(self.upload_survey(exported_xml).body), {'success' : True}, example)
            self.assertEqual(export_xml.export(self.db_path, exported), [], example)
            with open(exported, 'rb') as f:
                self.assertEqual(f.read(), exported_xml, example)

        with self.db.write() as conn:
            conn.execute(database.hits.update().values(invalid_retries=7))
        self.assertTrue(export_xml.differences(export_xml.survey_key(export_xml.load_survey(self.db_path)),
                                               export_xml.survey_key(export_xml.parse_xml(exported))))

    def test_documents_are_served_with_a_content_type_matching_their_name(self):
        self.login_admin()
        survey = SURVEY_XML.replace(b'</documents>', b'<document><name>style.css</name><content>p { color: red }</content></document></documents>')
        self.assertEqual(json.loads(self.upload_survey(survey).body), {'success' : True})
        css = self.request('GET', '/document/style.css')
        self.assertEqual((css.code, css.headers['Content-Type'], css.body), (200, 'text/css; charset=UTF-8', b'p { color: red }'))
        self.assertEqual(self.request('GET', '/document/doc1').headers['Content-Type'], 'text/html; charset=UTF-8')
        self.assertEqual(self.request('GET', '/document/missing.css').code, 404)

    def test_failed_upload_keeps_the_previous_survey(self):
        self.login_admin()
        self.upload_survey()
        broken = SURVEY_XML.replace(b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit>',
                                    b'<hit><hitid>h2</hitid><tasks>t1</tasks></hit><hit><hitid>h3</hitid><tasks>t1</tasks>'
                                    b'<validsubmission><invalidRetries>x</invalidRetries></validsubmission></hit>')
        self.assertEqual(json.loads(self.upload_survey(broken).body)['error'], 'ValueError: HIT h3: invalidRetries x is not an integer')
        info = json.loads(self.request('GET', '/admin/info/').body)
        self.assertEqual((info['hitinfo']['num_hits'], [e['event'] for e in info['events']]), (1, ['Uploaded: survey.xml']))
        self.assertEqual(json.loads(self.request('GET', '/admin/hits/').body), {'ids' : ['h1']})

    def test_upload_tolerates_commas_and_identical_duplicates(self):
        self.login_admin()
        survey = SURVEY_XML.replace(b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit>',
                                    b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit><hit><hitid>h1</hitid><tasks>t1</tasks></hit>'
                                    b'<hit><hitid>h2</hitid><tasks>t1,t1</tasks><exclusions>h1,\n h3</exclusions></hit>')
        result = json.loads(self.upload_survey(survey).body)
        self.assertEqual(result['warnings'], ['HITs defined more than once (identical copies ignored) (1: h1)',
                                              'lists separated by commas (read as spaces) (1: HIT h2)'])
        self.assertEqual(self._app.chit_controller.get_chit_by_id('h2').tasks, ['t1', 't1'])
        self.assertEqual(self._app.chit_controller.get_chit_by_id('h2').exclusions, ['h1', 'h3'])
        conflicting = SURVEY_XML.replace(b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit>',
                                         b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit><hit><hitid>h1</hitid><tasks>t1 t1</tasks></hit>')
        self.assertEqual(json.loads(self.upload_survey(conflicting).body)['error'],
                         'ValueError: HIT h1 is defined more than once with different content.')
        missing = SURVEY_XML.replace(b'<varname>link</varname>', b'')
        self.assertEqual(json.loads(self.upload_survey(missing).body)['error'], 'ValueError: A question in module about has no <varname>.')

    def test_check_xml_reports_problems_that_upload_or_workers_would_hit(self):
        survey = SURVEY_XML.replace(b'<hit><hitid>h1</hitid><tasks>t1</tasks></hit>',
                                    b'<hit><hitid>h1</hitid><tasks>t1 t9</tasks><exclusions>h2, h3</exclusions></hit>')
        path = os.path.join(self.tmp.name, 'survey.xml')
        with open(path, 'wb') as f:
            f.write(survey)
        findings = check_xml.check(path)
        self.assertEqual(list(findings.errors.values()), [["HIT h1: 't9'"]])
        self.assertEqual(findings.warnings['lists separated by commas (read as spaces)'], ['HIT h1'])
        self.assertEqual(findings.warnings['HIT excludes an unknown HIT'], ["HIT h1: 'h2'", "HIT h1: 'h3'"])
        with open(path, 'wb') as f:
            f.write(SURVEY_XML.replace(b'</tasks>\n  <hits>', b'<task><content>x</content><taskid>t1</taskid><modules>about</modules></task></tasks>\n  <hits>'))
        self.assertEqual(list(check_xml.check(path).errors.values()),
                         [['ValueError: Task t1 is defined more than once with different content.']])


def test_processes_sharing_a_sqlite_file_do_not_lose_writes():
    # two engines on one file behave like two app processes behind nginx
    with tempfile.TemporaryDirectory() as tmp:
        url = 'sqlite:///' + os.path.join(tmp, 'shared.sqlite3')
        dbs = [Database(url), Database(url)]
        try:
            CHITController(dbs[0]).create({'hitid' : 'h', 'tasks' : ['t'], 'invalidRetries' : 50})
            chit = CHITController(dbs[0]).get_chit_by_id('h')
            errors = []
            def submit_failed_hits(db):
                try:
                    for _ in range(40):
                        CHITController(db).add_completed_hit_validation_notpassed(chit=chit, worker_id='W')
                except Exception as x:
                    errors.append(x)
            threads = [threading.Thread(target=submit_failed_hits, args=(db,)) for db in dbs]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            assert errors == []
            chit = CHITController(dbs[1]).get_chit_by_id('h')
            assert len(chit.completed_hits_validation_notpassed) == 80
            assert len(chit.pending_extra_assignments) == 50
        finally:
            for db in dbs:
                db.dispose()
