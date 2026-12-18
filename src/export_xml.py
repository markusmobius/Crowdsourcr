"""Recreates the survey XML of a Crowdsourcr SQLite database, so the survey can be uploaded again.

The uploaded XML file itself is not stored, so it is rebuilt from the stored survey definition (modules, questions,
tasks, HITs, sets and documents). Iterators appear expanded and conditions in a normalized but equivalent form.
Every rebuilt file is read back with the survey parser and compared with the database; differences are reported.

Run from the src directory:

    python export_xml.py ../data/news_crowdsourcing_ne1.sqlite3
    python export_xml.py ../data/*.sqlite3 --out-dir /mnt/h/crowdsourcr-xml
"""
import argparse
import json
import os
import sqlite3
import sys
import xml.etree.ElementTree as ET

import jsonpickle

import Settings
import check_xml

sys.path.insert(0, Settings.CONFIG_PATH)
import app_config  # noqa: F401  (needed by models)
sys.path.pop(0)

LOGICAL_SEPARATORS = {'AND': '&', 'OR': '|'}
COMPARISONS = {'EQUAL': '==', 'NOTEQUAL': '!=', 'GREATEREQUAL': '>=', 'LESSEQUAL': '<='}


# Conditions are stored as jsonpickled Lexer objects (helpers/lexer_machine.py).

def _get(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def _condition_text(c):
    op = _get(c, 'op')
    variables = _get(c, 'variables') or []
    if op in ('INSET', 'NOTINSET'):
        return '%s{%s,%s}' % (op.lower(), variables[0], variables[1])
    if op == 'EXISTS':
        return 'exists{%s}' % variables[0]
    if op not in COMPARISONS:
        raise ValueError('unknown condition operator %r' % op)
    integers, strings = _get(c, 'values_integers') or [], _get(c, 'values_string') or []
    value = str(integers[0]) if integers else '"%s"' % strings[0]
    return '+'.join(variables) + COMPARISONS[op] + value


def _lexer_text(lex, sort):
    """Returns (text, number of top-level terms). Redundant brackets are removed."""
    while (_get(lex, 'logical') or 'NONE') == 'NONE' and not _get(lex, 'conditions') and len(_get(lex, 'fragments') or []) == 1:
        lex = _get(lex, 'fragments')[0]
    # single terms first: the parser stores them separately from bracketed groups, so this order is stable
    terms = [_condition_text(c) for c in _get(lex, 'conditions') or []]
    groups = []
    for fragment in _get(lex, 'fragments') or []:
        text, n = _lexer_text(fragment, sort)
        if n == 1:
            terms.append(text)
        else:
            groups.append('(' + text + ')')
    terms += groups
    if not terms:
        raise ValueError('empty condition')
    if sort:
        terms.sort()
    return LOGICAL_SEPARATORS.get(_get(lex, 'logical'), '&').join(terms), len(terms)


def condition_text(stored, sort=False):
    """Condition string for a stored condition; with sort=True a canonical form for comparisons."""
    if stored is None:
        return None
    return _lexer_text(jsonpickle.decode(stored, keys=False), sort)[0]


# Reading the database

def load_survey(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        q = lambda sql: conn.execute(sql).fetchall()
        survey = {
            'modules': [{'name': r['name'], 'header': r['header'], 'contentUpdate': r['content_update'],
                         'isomorphicModule': r['isomorphic_module'], 'questions': json.loads(r['questions'])}
                        for r in q('SELECT * FROM modules ORDER BY rowid')],
            'tasks': [{'taskid': r['taskid'], 'content': r['content'], 'isomorphicTask': r['isomorphic_task'],
                       'modules': json.loads(r['modules'])} for r in q('SELECT * FROM tasks ORDER BY rowid')],
            'hits': [{'hitid': r['hitid'], 'tasks': json.loads(r['tasks']), 'taskconditions': json.loads(r['taskconditions']),
                      'validCondition': r['valid_condition'], 'invalidRetries': r['invalid_retries'], 'exclusions': []}
                     for r in q('SELECT * FROM hits ORDER BY id')],
            'sets': [(r['name'], r['member']) for r in q('SELECT name, member FROM set_members ORDER BY id')],
            'documents': [(r['name'], r['content']) for r in q('SELECT name, content FROM documents ORDER BY rowid')],
        }
        hits = {h['hitid']: h for h in survey['hits']}
        for r in q('SELECT hitid, excluded_hitid FROM hit_exclusions ORDER BY rowid'):
            hits[r['hitid']]['exclusions'].append(r['excluded_hitid'])
    finally:
        conn.close()
    return survey


# Writing the XML

def _add(parent, tag, text=None):
    element = ET.SubElement(parent, tag)
    if text is not None:
        element.text = str(text)
    return element


def _add_question(parent, q):
    question = _add(parent, 'question')
    _add(question, 'varname', q['varname'])
    _add(question, 'questiontext', q.get('questiontext'))
    if q.get('helptext') is not None:
        _add(question, 'helptext', q['helptext'])
    _add(question, 'valuetype', q['valuetype'])
    if q.get('condition'):
        _add(question, 'condition', condition_text(q['condition']))
    if q.get('bonus') is not None:
        _add(question, 'bonus', q['bonus'])
        _add(question, 'bonuspoints', repr(float(q.get('bonuspoints') or 0)))
    if q.get('options'):
        options = _add(question, 'options')
        for key, value in q['options'].items():
            for v in (value if isinstance(value, list) else [value]):
                _add(options, key, v)
    content = q.get('content')
    if isinstance(content, list) and content:
        categories = _add(_add(question, 'content'), 'categories')
        for c in content:
            category = _add(categories, 'category')
            _add(category, 'text', c.get('text'))
            _add(category, 'value', c.get('value'))
            if c.get('aprioripermissable'):
                _add(category, 'aprioripermissable', 'true')
    elif isinstance(content, dict) and content:
        element = _add(question, 'content')
        for key, value in content.items():
            _add(element, key, value)


def _add_hit(parent, h, problems):
    hit = _add(parent, 'hit')
    _add(hit, 'hitid', h['hitid'])
    _add(hit, 'tasks', ' '.join(h['tasks']))
    if h['exclusions']:
        _add(hit, 'exclusions', ' '.join(h['exclusions']))
    # a task condition applies to every position of its task in the HIT
    conditions = {}
    for taskid, stored in zip(h['tasks'], h['taskconditions']):
        text = condition_text(stored) if stored else None
        if conditions.setdefault(taskid, text) != text:
            problems.append('HIT %s: task %s appears several times with different conditions' % (h['hitid'], taskid))
    if any(conditions.values()):
        taskconditions = _add(hit, 'taskconditions')
        for taskid, text in conditions.items():
            if text:
                taskcondition = _add(taskconditions, 'taskcondition')
                _add(taskcondition, 'taskid', taskid)
                _add(taskcondition, 'condition', text)
    if h['validCondition'] or h['invalidRetries']:
        validsubmission = _add(hit, 'validsubmission')
        if h['validCondition']:
            _add(validsubmission, 'condition', condition_text(h['validCondition']))
        if h['invalidRetries']:
            _add(validsubmission, 'invalidRetries', h['invalidRetries'])


def build_xml(survey):
    """Returns (ElementTree, problems)."""
    problems = []
    root = ET.Element('xml')
    modules = _add(root, 'modules')
    for m in survey['modules']:
        module = _add(modules, 'module')
        _add(module, 'name', m['name'])
        _add(module, 'header', m['header'])
        if m['contentUpdate'] is not None:
            _add(module, 'contentUpdate', m['contentUpdate'])
        if m['isomorphicModule'] is not None:
            _add(module, 'isomorphicmodule', m['isomorphicModule'])
        questions = _add(module, 'questions')
        for q in m['questions']:
            _add_question(questions, q)

    # tasks referred to documents by name, but the database stores the document content in the task
    document_names = {}
    for name, content in survey['documents']:
        document_names.setdefault(content, name)
    tasks = _add(root, 'tasks')
    for t in survey['tasks']:
        task = _add(tasks, 'task')
        _add(task, 'taskid', t['taskid'])
        _add(task, 'content', document_names.get(t['content'], t['content']))
        _add(task, 'modules', ' '.join(t['modules']))
        if t['isomorphicTask'] is not None:
            _add(task, 'isomorphictask', t['isomorphicTask'])

    hits = _add(root, 'hits')
    for h in survey['hits']:
        _add_hit(hits, h, problems)

    if survey['sets']:
        sets = _add(root, 'sets')
        members = {}
        for name, member in survey['sets']:
            members.setdefault(name, []).append(member)
        for name, values in members.items():
            s = _add(sets, 'set')
            _add(s, 'name', name)
            _add(s, 'members', ' '.join(values))

    documents = _add(root, 'documents')
    for name, content in survey['documents']:
        document = _add(documents, 'document')
        _add(document, 'name', name)
        _add(document, 'content', content)

    tree = ET.ElementTree(root)
    ET.indent(tree, space='  ')
    return tree, problems


# Checking the result

def _question_key(q):
    bonus = q.get('bonus')
    content = q.get('content') or []
    if isinstance(content, list):
        content = [{'text': c.get('text'), 'value': c.get('value'), 'aprioripermissable': bool(c.get('aprioripermissable'))}
                   for c in content]
    return {'varname': q['varname'], 'questiontext': q.get('questiontext'), 'helptext': q.get('helptext'),
            'valuetype': q['valuetype'], 'bonus': bonus,
            'bonuspoints': float(q.get('bonuspoints') or 0) if bonus is not None else 0.0,
            'options': q.get('options') or {}, 'content': content,
            'condition': condition_text(q.get('condition'), sort=True)}


def _hit_key(h):
    return {'hitid': h['hitid'], 'tasks': list(h['tasks']), 'exclusions': list(dict.fromkeys(h['exclusions'])),
            'invalidRetries': int(h['invalidRetries'] or 0),
            'validCondition': condition_text(h['validCondition'], sort=True),
            'taskconditions': [condition_text(c, sort=True) for c in h['taskconditions']]}


def survey_key(survey):
    return {
        'modules': [{'name': m['name'], 'header': m['header'], 'contentUpdate': m['contentUpdate'],
                     'isomorphicModule': m['isomorphicModule'], 'questions': [_question_key(q) for q in m['questions']]}
                    for m in survey['modules']],
        'tasks': [{k: t[k] for k in ('taskid', 'content', 'isomorphicTask', 'modules')} for t in survey['tasks']],
        'hits': [_hit_key(h) for h in survey['hits']],
        'sets': [list(s) for s in survey['sets']],
        'documents': dict(survey['documents']),
    }


def parse_xml(path):
    """The survey as the upload page would store it."""
    from models import XMLTask
    x = XMLTask(path)
    return {'modules': list(x.get_modules()), 'tasks': list(x.get_tasks()), 'hits': list(x.get_hits()),
            'sets': [(s['name'], s['member']) for s in x.get_sets()], 'documents': list(x.docs.items())}


def differences(expected, actual, limit=10):
    found = []
    for section in expected:
        a, b = expected[section], actual[section]
        if a == b:
            continue
        if isinstance(a, list):
            if len(a) != len(b):
                found.append('%s: %d in database, %d in XML' % (section, len(a), len(b)))
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    found.append('%s #%d: database %s != XML %s' % (section, i + 1, json.dumps(x)[:300], json.dumps(y)[:300]))
                    if len(found) >= limit:
                        return found
        else:
            found.append('%s differ' % section)
    return found


def export(path, out_path):
    """Writes the XML and returns a list of problems (empty if it recreates the survey exactly)."""
    survey = load_survey(path)
    tree, problems = build_xml(survey)
    tree.write(out_path, encoding='utf-8', xml_declaration=True)
    try:
        problems += differences(survey_key(survey), survey_key(parse_xml(out_path)))
    except Exception as x:
        problems.append('the XML cannot be read back: %s: %s' % (type(x).__name__, x))
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('databases', nargs='+', help='SQLite files of surveys')
    parser.add_argument('--out-dir', help='directory for the XML files (default: next to each database)')
    args = parser.parse_args()
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)

    failed = False
    for path in args.databases:
        name = os.path.splitext(os.path.basename(path))[0]
        out_path = os.path.join(args.out_dir or os.path.dirname(os.path.abspath(path)), name + '.xml')
        warnings = []
        try:
            problems = export(path, out_path)
            findings = check_xml.check(out_path)
            problems += list(findings.lines(findings.errors, 'error'))
            warnings = list(findings.lines(findings.warnings, 'warning'))
        except Exception as x:
            problems = ['FAILED: %s: %s' % (type(x).__name__, x)]
        print('%-8s %s -> %s' % ('PROBLEM' if problems else 'WARNING' if warnings else 'OK', path, out_path))
        for line in problems + warnings:
            print('   ' + line)
        failed = failed or bool(problems)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
