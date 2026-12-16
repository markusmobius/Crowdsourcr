import io
import json
import urllib.parse
import uuid
import zipfile
from http.cookies import SimpleCookie

import mongomock
import tornado.testing
import tornado.web

import app_config
from app import Application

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
        self.db = mongomock.MongoClient()['test_' + uuid.uuid4().hex]
        self.cookies = {}
        return Application(db=self.db)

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
        self.db.chits.insert_one({'hitid' : 'existing'})
        for path in ('/admin/download/', '/admin/bonusinfo/', '/admin/hits/', '/admin/tasks/t1', '/types/view/about'):
            self.assertEqual(self.request('GET', path).code, 403, path)
        self.assertEqual(self.upload_survey().code, 403)
        self.assertEqual(self.request('POST', '/admin/recruit/begin/').code, 403)
        self.assertEqual(self.db.chits.count_documents({'hitid' : 'existing'}), 1)

    def test_superadmin_endpoints_reject_regular_admins(self):
        self.db.admin.insert_one({'email' : 'admin@example.com'})
        self.login_admin('admin@example.com')
        self.assertEqual(self.request('GET', '/admin/hits/').code, 200)
        self.assertEqual(self.request('POST', '/admin/new/', data={'data' : json.dumps({'email' : 'x@example.com'})}).code, 403)
        self.assertIsNone(self.db.admin.find_one({'email' : 'x@example.com'}))

    def test_post_without_xsrf_token_is_rejected(self):
        response = self.request('POST', '/worker/login/', data={'workerid' : 'W1'}, xsrf=False)
        self.assertEqual(response.code, 403)
        self.assertNotIn('workerid', self.cookies)

    def test_forced_hit_view_requires_admin(self):
        response = self.request('POST', '/HIT/view/', data={'force' : 'true', 'hitid' : 'h1', 'workerid' : 'VICTIM'})
        self.assertEqual(response.code, 403)
        self.assertNotIn('workerid', self.cookies)
        self.assertIsNone(self.db.currentstatus.find_one({'workerid' : 'VICTIM'}))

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
        import datetime
        from helpers import utcnow
        now = utcnow()
        self.db.mturkconnections.insert_one({'invalidReplacementIntervalSeconds' : 600})
        self.db.chits.insert_one({'hitid' : 'h', 'tasks' : [], 'num_pending_extra_assignments' : 2, 'num_extra_assignments' : 0,
                                  'pending_extra_assignments' : [now - datetime.timedelta(hours=1), now]})
        controller = self._app.chit_controller
        self.assertEqual(controller.convert_pending_to_extra(), 1)
        self.assertEqual(controller.convert_pending_to_extra(), 0)
        chit = self.db.chits.find_one({'hitid' : 'h'})
        self.assertEqual((chit['num_pending_extra_assignments'], chit['num_extra_assignments'], len(chit['pending_extra_assignments'])), (1, 1, 1))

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
