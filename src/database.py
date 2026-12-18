"""Database schema and transaction handling (SQLAlchemy Core).

Only the controllers in src/controllers use this module directly.
"""
import contextlib
import threading

from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, MetaData, String, Table,
                        Text, create_engine, event)
from sqlalchemy.pool import StaticPool

metadata = MetaData()

ID = String(255)

admins = Table('admins', metadata,
    Column('email', String(320), primary_key=True))

# Survey definition (replaced on every XML upload)

modules = Table('modules', metadata,
    Column('name', ID, primary_key=True),
    Column('header', Text),
    Column('content_update', Text),
    Column('isomorphic_module', ID),
    Column('questions', JSON, nullable=False))

tasks = Table('tasks', metadata,
    Column('taskid', ID, primary_key=True),
    Column('content', Text),
    Column('isomorphic_task', ID),
    Column('modules', JSON, nullable=False))

hits = Table('hits', metadata,
    Column('id', Integer, primary_key=True),  # upload order, which is the order HITs are handed out
    Column('hitid', ID, nullable=False, unique=True),
    Column('tasks', JSON, nullable=False),
    Column('taskconditions', JSON, nullable=False),
    Column('valid_condition', Text),
    Column('invalid_retries', Integer, nullable=False, default=0),
    Column('num_extra_assignments', Integer, nullable=False, default=0))

# A worker who has responses for an excluded HIT may not take this HIT.
hit_exclusions = Table('hit_exclusions', metadata,
    Column('hitid', ID, ForeignKey('hits.hitid'), primary_key=True),
    Column('excluded_hitid', ID, primary_key=True))

completed_hits = Table('completed_hits', metadata,
    Column('id', Integer, primary_key=True),
    Column('hitid', ID, ForeignKey('hits.hitid'), nullable=False),
    Column('worker_id', ID, nullable=False),
    Column('turk_verify_code', String(32), nullable=False),
    Column('valid', Boolean, nullable=False),
    Index('ix_completed_hits_hitid_valid', 'hitid', 'valid'),
    Index('ix_completed_hits_worker_id', 'worker_id'))

# Failed submissions waiting to be replaced by an extra MTurk assignment.
pending_extra_assignments = Table('pending_extra_assignments', metadata,
    Column('id', Integer, primary_key=True),
    Column('hitid', ID, ForeignKey('hits.hitid'), nullable=False, index=True),
    Column('created_at', DateTime, nullable=False))

documents = Table('documents', metadata,
    Column('name', ID, primary_key=True),
    Column('content', Text))

set_members = Table('set_members', metadata,
    Column('id', Integer, primary_key=True),
    Column('name', ID, nullable=False, index=True),
    Column('member', ID, nullable=False))

# Worker activity

responses = Table('responses', metadata,
    Column('id', Integer, primary_key=True),
    Column('hitid', ID, nullable=False),
    Column('taskid', ID, nullable=False),
    Column('workerid', ID, nullable=False),
    Column('submitted', DateTime, nullable=False),
    Column('submit_status', Integer, nullable=False, default=0),  # 0 in process, 1 valid, 2 failed validation
    Column('response', JSON, nullable=False),
    Index('ix_responses_worker_hit_task', 'workerid', 'hitid', 'taskid'),
    Index('ix_responses_submit_status', 'submit_status'))

current_status = Table('current_status', metadata,
    Column('workerid', ID, primary_key=True),
    Column('hitid', ID),
    Column('taskindex', Integer))

worker_pings = Table('worker_pings', metadata,
    Column('hitid', ID, primary_key=True),
    Column('lastping', DateTime, nullable=False))

hit_loads = Table('hit_loads', metadata,
    Column('id', Integer, primary_key=True),
    Column('workerid', ID, nullable=False),
    Column('hitid', ID, nullable=False),
    Column('time', DateTime, nullable=False))

bonus_info = Table('bonus_info', metadata,
    Column('workerid', ID, primary_key=True),
    Column('percent', Float),
    Column('explanation', JSON),
    Column('possible', Float),
    Column('earned', Float),
    Column('rawpct', Float),
    Column('best', Float))

paid_bonus = Table('paid_bonus', metadata,
    Column('id', Integer, primary_key=True),
    Column('workerid', ID, nullable=False, index=True),
    Column('percent', Float),
    Column('amount', Float, nullable=False),
    Column('assignmentid', ID))

# Kept across survey uploads

events = Table('events', metadata,
    Column('id', Integer, primary_key=True),
    Column('date', DateTime, nullable=False, index=True),
    Column('event', Text, nullable=False))

# Single row (id 1) holding the MTurk settings and the current HIT.
mturk_connection = Table('mturk_connection', metadata,
    Column('id', Integer, primary_key=True),
    Column('settings', JSON, nullable=False))

SURVEY_TABLES = [t for t in metadata.sorted_tables if t not in (admins, events, mturk_connection)]

MEMORY_URLS = ('sqlite://', 'sqlite:///:memory:')


class Database(object):
    """Engine plus transaction helpers.

    Use `with db.read() as conn:` for queries and `with db.write() as conn:` for changes. Transactions are
    per thread and reentrant, so a controller method may call another one inside its transaction.
    """
    def __init__(self, url, **engine_kwargs):
        if url in MEMORY_URLS:
            # one shared connection, otherwise every connection gets its own empty database
            engine_kwargs.setdefault('poolclass', StaticPool)
            engine_kwargs.setdefault('connect_args', {'check_same_thread' : False})
        self.engine = create_engine(url, **engine_kwargs)
        if self.engine.dialect.name == 'sqlite':
            _configure_sqlite(self.engine, wal=url not in MEMORY_URLS)
        self._local = threading.local()
        metadata.create_all(self.engine)

    def read(self):
        return self._transaction(write=False)

    def write(self):
        return self._transaction(write=True)

    @contextlib.contextmanager
    def _transaction(self, write):
        conn = getattr(self._local, 'conn', None)
        if conn is not None:
            if write and not self._local.write:
                raise RuntimeError("Cannot write inside a read transaction; open a write transaction instead.")
            yield conn
            return
        with self.engine.connect() as conn:
            conn.execution_options(crowdsourcr_write=write)
            with conn.begin():
                self._local.conn, self._local.write = conn, write
                try:
                    yield conn
                finally:
                    self._local.conn = None

    def clear_survey(self):
        with self.write() as conn:
            for table in reversed(SURVEY_TABLES):
                conn.execute(table.delete())

    def drop_all(self):
        metadata.drop_all(self.engine)

    def dispose(self):
        self.engine.dispose()


def _configure_sqlite(engine, wal):
    @event.listens_for(engine, 'connect')
    def on_connect(dbapi_connection, connection_record):
        # SQLAlchemy emits BEGIN itself (see on_begin) instead of the sqlite3 module
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.execute('PRAGMA busy_timeout=10000')
        if wal:
            # readers do not block the writer, which matters when several app processes share the file
            cursor.execute('PRAGMA journal_mode=WAL')
            cursor.execute('PRAGMA synchronous=NORMAL')
        cursor.close()

    @event.listens_for(engine, 'begin')
    def on_begin(conn):
        # Write transactions take the write lock up front. A read transaction that later writes fails
        # immediately (SQLITE_BUSY) if another process wrote in between, instead of waiting for the lock.
        immediate = conn.get_execution_options().get('crowdsourcr_write')
        conn.exec_driver_sql('BEGIN IMMEDIATE' if immediate else 'BEGIN')
