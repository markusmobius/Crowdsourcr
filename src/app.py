import asyncio
import os
import sys
import traceback

import tornado.httpserver
import tornado.ioloop
import tornado.options
import tornado.web

import Settings

from tornado.options import define, options

define('config', default="config.json", help="JSON file (in the config directory) with config parameters such as Google authentication, AWS mTurk parameters, port, environment, and database", type=str)
define('environment', default=None, help="server environment (development or production); overrides the config file", type=str)
define('port', default=None, help="port to listen on; overrides the config file", type=int)
define('db_name', default=None, help="database name, stored as data/DB_NAME.sqlite3; overrides the config file", type=str)
define('database_url', default=None, help="SQLAlchemy database URL; takes precedence over db_name; overrides the config file", type=str)
define('make_payments', default=None, help="whether this process approves MTurk assignments; overrides the config file", type=bool)
define('drop', default="", help="pass REALLYREALLY to drop the db", type=str)
define('daemonize', default=False, help="set whether this process should run as a daemon (linux/unix-only)", type=bool)

sys.path.insert(0, Settings.CONFIG_PATH)
import app_config
sys.path.pop(0)

import controllers
import handlers
from database import Database


def database_url():
    if app_config.database_url :
        return app_config.database_url
    os.makedirs(Settings.DATA_PATH, exist_ok=True)
    return 'sqlite:///' + os.path.abspath(os.path.join(Settings.DATA_PATH, app_config.db_name + '.sqlite3'))


class Application(tornado.web.Application):
    def __init__(self, db=None):
        self.db = db if db is not None else Database(database_url())

        settings = {
            "template_path":Settings.TEMPLATE_PATH,
            "static_path":Settings.STATIC_PATH,
            "static_handler_class": handlers.SecureStaticFileHandler,
            "default_handler_class": handlers.NotFoundHandler,
            "doc_path":Settings.DOC_PATH,
            "debug":Settings.DEBUG,
            "cookie_secret": app_config.cookie_secret,
            "xsrf_cookies": True,
            "xsrf_cookie_kwargs": {"samesite": "Lax"},
            "root_path": Settings.ROOT_PATH,
            "login_url": "/admin/login/",
            "environment" : app_config.environment,
            "google_oauth" :{"key": app_config.google.get('client_id'), "secret": app_config.google.get('client_secret')}
        }
        if not settings["cookie_secret"]:
            raise RuntimeError("No cookie secret configured; call app_config.populate_config() first.")

        static_page = handlers.SecureStaticFileHandler
        app_handlers = [
            (r'/', tornado.web.RedirectHandler, {"url" : "/doc/"}),
            (r'/doc', tornado.web.RedirectHandler, {"url" : "/doc/"}),
            (r'/doc/(.*)', static_page, dict(path=settings['doc_path'], default_filename='index.html')),
            (r'/types/view/(.*)', handlers.CTypeViewHandler),
            (r'/admin/?()', static_page, dict(path=settings['static_path'], default_filename='admin.html')),
            (r'/admin/login/?', handlers.GoogleLoginHandler),
            (r'/admin/logout/?', handlers.LogoutHandler),
            (r'/admin/download/?', handlers.CSVDownloadHandler),
            (r'/admin/recruit/?', handlers.RecruitingInfoHandler),
            (r'/admin/recruit/end/?', handlers.RecruitingEndHandler),
            (r'/admin/recruit/begin/?', handlers.RecruitingBeginHandler),
            (r'/admin/all/?', handlers.AdminAllHandler),
            (r'/admin/new/?', handlers.AdminCreateHandler),
            (r'/admin/remove/?', handlers.AdminRemoveHandler),
            (r'/admin/info/?', handlers.AdminInfoHandler),
            (r'/admin/hits/?', handlers.AdminHitInfoHandler),
            (r'/admin/bonusinfo/?', handlers.BonusInfoHandler),
            (r'/admin/hits/(.+)', handlers.AdminHitInfoHandler),
            (r'/admin/tasks/(.+)', handlers.AdminTaskInfoHandler),
            (r'/admin/xmlupload/?', handlers.XMLUploadHandler),
            (r'/document/(.+)', handlers.DocumentViewHandler),
            (r'/HIT/?()', static_page, dict(path=settings['static_path'], default_filename='hit.html')),
            (r'/HIT/view/?', handlers.CHITViewHandler),
            (r'/HIT/submit/?', handlers.CResponseHandler),
            (r'/HIT/return/?', handlers.CHITReturnHandler),
            (r'/worker/login/?', handlers.WorkerLoginHandler),
            (r'/worker/ping/?', handlers.WorkerPingHandler),
        ]
        tornado.web.Application.__init__(self, app_handlers, **settings)

        self.currentstatus_controller = controllers.CurrentStatusController(self.db)
        self.ctype_controller = controllers.CTypeController(self.db)
        self.ctask_controller = controllers.CTaskController(self.db)
        self.admin_controller = controllers.AdminController(self.db)
        self.chit_controller = controllers.CHITController(self.db)
        self.set_controller = controllers.SetController(self.db)
        self.cdocument_controller = controllers.CDocumentController(self.db)
        self.xmltask_controller = controllers.XMLTaskController(self.db)
        self.cresponse_controller = controllers.CResponseController(self.db)
        self.mturkconnection_controller = controllers.MTurkConnectionController(self.db)
        self.event_controller = controllers.EventController(self.db)
        self.bonus_controller = controllers.BonusController(self.db)
        self.periodic_callbacks = []

    @property
    def logging(self) :
        return Settings.logging

    def start_periodic_tasks(self):
        """Must be called from within the running event loop."""
        if app_config.make_payments :
            self._start_periodic(self._make_payments, 1000 * 10) # 10 seconds
        self._start_periodic(self._add_extra_assignments, 1000 * 30) # 30 seconds

    def _start_periodic(self, callback, callback_time):
        pc = tornado.ioloop.PeriodicCallback(callback, callback_time)
        pc.start()
        self.periodic_callbacks.append(pc)

    async def _make_payments(self):
        # boto3 and the database driver are blocking, so run them off the event loop
        self.logging.info("Attempting automatic payments.")
        try :
            await tornado.ioloop.IOLoop.current().run_in_executor(
                None, lambda: self.mturkconnection_controller.make_payments(environment=self.settings['environment']))
            self.logging.info("Automatic payments done.")
        except Exception :
            self.logging.exception("Error in automatic payer.")

    async def _add_extra_assignments(self):
        def _work():
            self.logging.info("Checking pending HITs")
            extra_assignments = self.chit_controller.convert_pending_to_extra()
            if extra_assignments > 0:
                self.logging.info(f"adding {extra_assignments} extra assignments")
                self.mturkconnection_controller.add_assignment(extra_assignments=extra_assignments,
                                                               environment=self.settings['environment'])
        try:
            await tornado.ioloop.IOLoop.current().run_in_executor(None, _work)
        except Exception:
            self.logging.exception("Error adding extra assignments.")


def drop_database():
    db = Database(database_url())
    db.drop_all()
    db.dispose()
    print("Cleared.")


async def serve():
    application = Application()
    http_server = tornado.httpserver.HTTPServer(application)
    try :
        http_server.listen(app_config.port)
    except Exception :
        traceback.print_exc()
        os._exit(1) # since it otherwise hangs
    application.start_periodic_tasks()
    Settings.logging.info("Started news_crowdsourcer in %s mode on port %s." % (app_config.environment, app_config.port))
    await asyncio.Event().wait()


def start() :
    try :
        asyncio.run(serve())
    except KeyboardInterrupt :
        pass


def start_as_daemon() :
    import daemon
    import pid
    log_file = 'tornado.%s.log' % app_config.port
    log = open(os.path.join(Settings.LOG_PATH, log_file), 'a+')
    pidfile_path = os.path.join(Settings.PIDFILE_PATH, '%d.pid' % app_config.port)
    pid.check(pidfile_path)
    with daemon.DaemonContext(stdout=log, stderr=log, working_directory='.') :
        pid.write(pidfile_path)
        try :
            start()
        except Exception as err :
            Settings.logging.exception("Main ioloop exception, removing pid")
            Settings.logging.exception("Exited from: %s" % err)
            Settings.logging.exception(traceback.format_exc())
            Settings.logging.info(" * * * EXITING DUE TO ERROR * * * ")
        else :
            Settings.logging.info(" * * * EXITING NORMALLY * * * ")
        pid.remove(pidfile_path)


def apply_command_line_overrides():
    for name in ('environment', 'port', 'db_name', 'database_url', 'make_payments'):
        value = getattr(options, name)
        if value is not None:
            setattr(app_config, name, value)


def main():
    tornado.options.parse_command_line()
    app_config.populate_config(options.config)
    apply_command_line_overrides()
    if options.drop == "REALLYREALLY" :
        drop_database()
        return
    if options.daemonize :
        start_as_daemon()
    else :
        start()

if __name__ == "__main__":
    main()