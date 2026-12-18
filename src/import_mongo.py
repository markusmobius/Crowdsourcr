"""Converts surveys from the old MongoDB version of Crowdsourcr into SQLite files.

Each MongoDB database (one per survey, the old ``db_name``) becomes ``data/<db_name>.sqlite3``, which the app
opens with ``--db_name=<db_name>``. Run from the src directory while the old MongoDB is running:

    pip install "pymongo<4.18"   # PyMongo 4.18 and newer cannot connect to MongoDB 4.2 or older
    python import_mongo.py --mongo-url mongodb://127.0.0.1:27018              # all surveys
    python import_mongo.py --mongo-url mongodb://127.0.0.1:27018 NAME1 NAME2  # selected surveys

Fields that older versions of Crowdsourcr did not store are filled with the defaults the app uses; the
conversion report lists every such change. Keep a mongodump of the original data as the authoritative archive.
"""
import argparse
import datetime
import logging
import os
import sys

from sqlalchemy import func, select

import Settings

sys.path.insert(0, Settings.CONFIG_PATH)
import app_config  # noqa: F401  (needed by models)
sys.path.pop(0)

import database as t
from database import Database

COLLECTIONS = ('admin', 'ctypes', 'ctasks', 'chits', 'cresponses', 'cdocs', 'sets', 'events', 'mturkconnections',
               'paid_bonus', 'bonus_info', 'currentstatus', 'workerpings', 'chitloads')
SYSTEM_DATABASES = ('admin', 'config', 'local')
QUESTION_FIELDS = ('varname', 'condition', 'questiontext', 'helptext', 'options', 'valuetype', 'bonus', 'bonuspoints',
                   'content')
DEFAULT_INVALID_REPLACEMENT_INTERVAL_SECONDS = 600


class Report(object):
    def __init__(self):
        self.notes = {}

    def note(self, message):
        self.notes[message] = self.notes.get(message, 0) + 1

    def lines(self):
        return ['%s (%d)' % (m, n) if n > 1 else m for m, n in self.notes.items()]


def jsonable(value):
    """Converts BSON values (ObjectId, datetime, ...) inside documents into JSON-compatible values."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, datetime.datetime):
        return naive_utc(value).isoformat()
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    return str(value)


def naive_utc(value):
    if value.tzinfo is not None:
        value = value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value


def doc_time(doc, field):
    """The datetime in doc[field], falling back to the creation time encoded in the document's ObjectId."""
    value = doc.get(field)
    if isinstance(value, datetime.datetime):
        return naive_utc(value)
    generation_time = getattr(doc.get('_id'), 'generation_time', None)
    return naive_utc(generation_time) if generation_time else None


def to_float(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def unique_by(rows, key, label, report):
    """Keeps the last row for each key (later documents overwrote earlier ones in the old app)."""
    result = {}
    for row in rows:
        if row[key] in result:
            report.note('%s: duplicate %s %r, kept the last one' % (label, key, row[key]))
        result[row[key]] = row
    return list(result.values())


def convert_question(q, report):
    q = dict(q)
    for k in [k for k in q if k not in QUESTION_FIELDS]:
        report.note('modules: dropped unknown question field %r' % k)
        del q[k]
    if q.get('bonuspoints') is None:
        q['bonuspoints'] = 1.0
        report.note('modules: question without bonuspoints set to 1.0')
    q.setdefault('content', [])
    return jsonable(q)


def convert(source, report):
    """Maps old MongoDB collections ({name: [documents in insertion order]}) to rows of the new tables."""
    get = lambda name: source.get(name, [])
    rows = {}

    rows[t.admins] = [{'email': e} for e in dict.fromkeys(str(d['email']).strip() for d in get('admin') if d.get('email'))]

    rows[t.modules] = unique_by([{'name': d['name'],
                                  'header': d.get('header'),
                                  'content_update': d.get('contentUpdate'),
                                  'isomorphic_module': d.get('isomorphicModule'),
                                  'questions': [convert_question(q, report) for q in d.get('questions') or []]}
                                 for d in get('ctypes')], 'name', 'modules', report)

    rows[t.tasks] = unique_by([{'taskid': d['taskid'],
                                'content': d.get('content'),
                                'isomorphic_task': d.get('isomorphicTask'),
                                'modules': list(d.get('modules') or [])}
                               for d in get('ctasks')], 'taskid', 'tasks', report)

    hits, exclusions, completed, pending = [], [], [], []
    for d in unique_by(list(get('chits')), 'hitid', 'hits', report):
        hitid = d['hitid']
        tasks = list(d.get('tasks') or [])
        taskconditions = d.get('taskconditions')
        if taskconditions is None:
            taskconditions = [None] * len(tasks)
        hits.append({'hitid': hitid, 'tasks': tasks, 'taskconditions': jsonable(taskconditions),
                     'valid_condition': d.get('validCondition'),
                     'invalid_retries': to_int(d.get('invalidRetries')),
                     'num_extra_assignments': to_int(d.get('num_extra_assignments'))})
        exclusions += [{'hitid': hitid, 'excluded_hitid': e} for e in dict.fromkeys(d.get('exclusions') or [])]
        for valid, field in ((True, 'completed_hits'), (False, 'completed_hits_validation_notpassed')):
            for c in d.get(field) or []:
                completed.append({'hitid': hitid, 'worker_id': c.get('worker_id') or '',
                                  'turk_verify_code': c.get('turk_verify_code') or '', 'valid': valid})
        for created_at in d.get('pending_extra_assignments') or []:
            if isinstance(created_at, datetime.datetime):
                pending.append({'hitid': hitid, 'created_at': naive_utc(created_at)})
    rows[t.hits], rows[t.hit_exclusions], rows[t.completed_hits], rows[t.pending_extra_assignments] = \
        hits, exclusions, completed, pending

    rows[t.documents] = unique_by([{'name': d['name'], 'content': d.get('content')} for d in get('cdocs')],
                                  'name', 'documents', report)
    rows[t.set_members] = [{'name': d['name'], 'member': str(d['member'])} for d in get('sets')
                           if d.get('name') is not None and d.get('member') is not None]

    # older versions did not store submitStatus; derive it the way the app sets it when a HIT is finished
    finished = {(c['hitid'], c['worker_id']): 1 if c['valid'] else 2 for c in completed}
    responses = []
    for d in get('cresponses'):
        if not (d.get('hitid') and d.get('taskid') and d.get('workerid')):
            report.note('responses: skipped response without hitid, taskid or workerid')
            continue
        status = d.get('submitStatus')
        if status is None:
            status = finished.get((d['hitid'], d['workerid']), 0)
            report.note('responses: missing submitStatus derived from HIT completions')
        responses.append({'hitid': d['hitid'], 'taskid': d['taskid'], 'workerid': d['workerid'],
                          'submitted': doc_time(d, 'submitted'), 'submit_status': to_int(status),
                          'response': jsonable(d.get('response') or [])})
    rows[t.responses] = responses

    rows[t.current_status] = unique_by([{'workerid': d['workerid'], 'hitid': d.get('hitid'),
                                         'taskindex': to_int(d.get('taskindex'), None)}
                                        for d in get('currentstatus') if d.get('workerid')],
                                       'workerid', 'current_status', report)
    rows[t.worker_pings] = unique_by([{'hitid': d['hitid'], 'lastping': doc_time(d, 'lastping')}
                                      for d in get('workerpings') if d.get('hitid')], 'hitid', 'worker_pings', report)
    rows[t.hit_loads] = [{'workerid': d['workerid'], 'hitid': d['hitid'], 'time': doc_time(d, 'time')}
                         for d in get('chitloads') if d.get('workerid') and d.get('hitid')]

    rows[t.bonus_info] = unique_by([{'workerid': d['workerid'], 'percent': to_float(d.get('percent')),
                                     'explanation': jsonable(d.get('explanation')),
                                     'possible': to_float(d.get('possible')), 'earned': to_float(d.get('earned')),
                                     'rawpct': to_float(d.get('rawpct')), 'best': to_float(d.get('best'))}
                                    for d in get('bonus_info') if d.get('workerid')], 'workerid', 'bonus_info', report)
    rows[t.paid_bonus] = [{'workerid': d['workerid'], 'percent': to_float(d.get('percent')),
                           'amount': to_float(d.get('amount')) or 0.0, 'assignmentid': d.get('assignmentid')}
                          for d in get('paid_bonus') if d.get('workerid')]

    rows[t.events] = [{'date': doc_time(d, 'date'), 'event': str(d.get('event', ''))} for d in get('events')]

    connections = list(get('mturkconnections'))
    if len(connections) > 1:
        report.note('mturk_connection: %d settings documents, kept the last one' % len(connections))
    settings = None
    if connections:
        settings = jsonable({k: v for k, v in connections[-1].items() if k != '_id'})
        if 'invalidReplacementIntervalSeconds' not in settings:
            settings['invalidReplacementIntervalSeconds'] = DEFAULT_INVALID_REPLACEMENT_INTERVAL_SECONDS
            report.note('mturk_connection: missing invalidReplacementIntervalSeconds set to %d'
                        % DEFAULT_INVALID_REPLACEMENT_INTERVAL_SECONDS)
    rows[t.mturk_connection] = [{'id': 1, 'settings': settings}] if settings is not None else []

    for table, key in ((t.responses, 'submitted'), (t.worker_pings, 'lastping'), (t.hit_loads, 'time'), (t.events, 'date')):
        missing = [r for r in rows[table] if r[key] is None]
        if missing:
            report.note('%s: dropped %d rows without a %s date' % (table.name, len(missing), key))
            rows[table] = [r for r in rows[table] if r[key] is not None]
    return rows


def import_survey(source, db):
    """Writes one old survey into an empty database. Returns (row counts, report)."""
    report = Report()
    rows = convert(source, report)
    with db.write() as conn:
        for table in t.metadata.sorted_tables:
            if conn.scalar(select(func.count()).select_from(table)):
                raise RuntimeError('Target database is not empty (table %s).' % table.name)
        for table in t.metadata.sorted_tables:
            if rows.get(table):
                conn.execute(table.insert(), rows[table])
    check_survey(db, report)
    return {table.name: len(rows.get(table, [])) for table in t.metadata.sorted_tables}, report


def check_survey(db, report):
    """Loads every module and HIT the way the app does, so incompatible data shows up now rather than later."""
    from controllers import CHITController, CTypeController
    modules = CTypeController(db)
    for name in modules.get_names():
        try:
            if any(q is None for q in modules.get_by_name(name).questions):
                report.note('PROBLEM: module %r has a question of unknown type' % name)
        except Exception as x:
            report.note('PROBLEM: module %r cannot be loaded: %s: %s' % (name, type(x).__name__, x))
    hits = CHITController(db)
    for hitid in hits.get_chit_ids():
        try:
            hits.get_chit_by_id(hitid)
        except Exception as x:
            report.note('PROBLEM: HIT %r cannot be loaded: %s: %s' % (hitid, type(x).__name__, x))


def has_survey_data(mongo_db):
    return any(mongo_db[c].estimated_document_count() for c in ('ctypes', 'ctasks', 'chits', 'cresponses'))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('databases', nargs='*', help='MongoDB databases to convert (default: all that contain a survey)')
    parser.add_argument('--mongo-url', default='mongodb://127.0.0.1:27017')
    parser.add_argument('--out-dir', default=Settings.DATA_PATH, help='directory for the SQLite files (default: data/)')
    parser.add_argument('--overwrite', action='store_true', help='replace existing SQLite files')
    args = parser.parse_args()
    logging.getLogger('pymongo').setLevel(logging.WARNING)

    try:
        import pymongo
    except ImportError:
        sys.exit('pymongo is required for the conversion: pip install "pymongo<4.18"')
    client = pymongo.MongoClient(args.mongo_url, serverSelectionTimeoutMS=5000)
    names = args.databases or [n for n in client.list_database_names()
                               if n not in SYSTEM_DATABASES and has_survey_data(client[n])]
    os.makedirs(args.out_dir, exist_ok=True)

    failed = False
    for name in names:
        path = os.path.abspath(os.path.join(args.out_dir, name + '.sqlite3'))
        print('== %s -> %s' % (name, path))
        if os.path.exists(path):
            if not args.overwrite:
                print('   exists; skipped (use --overwrite to replace)')
                continue
            for suffix in ('', '-wal', '-shm'):
                if os.path.exists(path + suffix):
                    os.remove(path + suffix)
        mongo_db = client[name]
        source = {c: list(mongo_db[c].find().sort('_id', 1)) for c in COLLECTIONS}
        db = Database('sqlite:///' + path)
        try:
            counts, report = import_survey(source, db)
        except Exception as x:
            failed = True
            print('   FAILED: %s: %s' % (type(x).__name__, x))
            continue
        finally:
            db.dispose()
        print('   ' + ', '.join('%s=%d' % (k, v) for k, v in counts.items() if v))
        for line in report.lines():
            print('   note: ' + line)
            failed = failed or line.startswith('PROBLEM')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
