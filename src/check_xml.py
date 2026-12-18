"""Checks survey XML files before uploading them.

Each file is imported exactly as the upload page would, into a throwaway in-memory database, so every error that
would make the upload fail is reported. Then references are checked that upload fine but fail or misbehave while
workers take the survey (unknown modules or tasks, conditions on unknown variables, unknown sets, ...).

Run from the src directory:

    python check_xml.py survey.xml other_survey.xml
"""
import argparse
import collections
import os
import sys

import jsonpickle

import Settings

sys.path.insert(0, Settings.CONFIG_PATH)
import app_config  # noqa: F401  (needed by models)
sys.path.pop(0)

QUESTION_TYPES = ('categorical', 'eventlistener', 'resizewindow', 'numeric', 'text', 'autocomplete', 'approximatetext',
                  'url', 'comment', 'imageupload')
EXAMPLES_PER_KIND = 3


class Findings(object):
    """Errors and warnings, grouped by kind so that repeated problems are summarized."""
    def __init__(self):
        self.errors = collections.OrderedDict()
        self.warnings = collections.OrderedDict()

    def error(self, kind, detail):
        self.errors.setdefault(kind, []).append(detail)

    def warn(self, kind, detail):
        self.warnings.setdefault(kind, []).append(detail)

    def lines(self, group, label):
        for kind, details in group.items():
            yield '%s: %s' % (label, kind)
            for d in details[:EXAMPLES_PER_KIND]:
                yield '    ' + d
            if len(details) > EXAMPLES_PER_KIND:
                yield '    ... and %d more' % (len(details) - EXAMPLES_PER_KIND)


def _variables(stored_condition):
    lex = jsonpickle.decode(stored_condition, keys=False)
    return list(getattr(lex, 'varlist', [])), list(getattr(lex, 'setlist', []))


def _matches(variable, names):
    """exists{prefix*} matches every name starting with prefix."""
    if variable.endswith('*'):
        return any(n.startswith(variable[:-1]) for n in names)
    return variable in names


def _duplicates(values):
    return sorted(v for v, n in collections.Counter(values).items() if n > 1)


def check_references(modules, tasks, hits, sets, findings):
    module_vars = {m['name']: [q['varname'] for q in m['questions']] for m in modules}
    task_modules = {t['taskid']: t['modules'] for t in tasks}
    hit_ids = {h['hitid'] for h in hits}
    set_names = {s['name'] for s in sets}

    for m in modules:
        for q in m['questions']:
            where = 'module %s, question %s' % (m['name'], q['varname'])
            if q['valuetype'] not in QUESTION_TYPES:
                findings.error('unknown question valuetype', '%s: %r' % (where, q['valuetype']))
            if q['valuetype'] == 'categorical' and not q.get('content'):
                findings.warn('categorical question without categories', where)
            if q.get('condition'):
                variables, used_sets = _variables(q['condition'])
                for v in variables:
                    if not _matches(v, module_vars[m['name']]):
                        findings.warn('question condition uses a variable that is not a question of the same module',
                                      '%s: %r' % (where, v))
                if used_sets:
                    findings.warn('question conditions cannot use sets; the question would never be shown',
                                  '%s: %s' % (where, ', '.join(used_sets)))

    used_modules = set()
    for t in tasks:
        for name in t['modules']:
            used_modules.add(name)
            if name not in module_vars:
                findings.error('task uses an unknown module (workers would get an error on this task)',
                               'task %s: %r' % (t['taskid'], name))

    def check_condition(where, stored, hit_tasks):
        variables, used_sets = _variables(stored)
        for v in variables:
            if v == '$workerid':
                continue
            parts = v.split('*', 2)
            if len(parts) != 3:
                findings.warn('condition variable must be $workerid or task*module*variable', '%s: %r' % (where, v))
            elif parts[0] not in hit_tasks:
                findings.warn('condition refers to a task that is not part of the HIT', '%s: %r' % (where, v))
            elif parts[1] not in task_modules.get(parts[0], []):
                findings.warn('condition refers to a module that the task does not use', '%s: %r' % (where, v))
            elif not _matches(parts[2], module_vars.get(parts[1], [])):
                findings.warn('condition refers to a question that the module does not have', '%s: %r' % (where, v))
        for s in used_sets:
            if s not in set_names:
                findings.warn('condition uses an unknown set', '%s: %r' % (where, s))

    used_tasks = set()
    for h in hits:
        where = 'HIT %s' % h['hitid']
        for taskid in h['tasks']:
            used_tasks.add(taskid)
            if taskid not in task_modules:
                findings.error('HIT uses an unknown task (workers would get an error on this HIT)', '%s: %r' % (where, taskid))
        for excluded in h['exclusions']:
            if excluded in hit_ids:
                continue
            if ',' in excluded:
                findings.warn('exclusions must be separated by spaces, not commas; these exclusions have no effect',
                              '%s: %r' % (where, excluded))
            else:
                findings.warn('HIT excludes an unknown HIT', '%s: %r' % (where, excluded))
        for taskid, condition in zip(h['tasks'], h['taskconditions']):
            if condition:
                check_condition('%s, condition of task %s' % (where, taskid), condition, h['tasks'])
        if h.get('validCondition'):
            check_condition('%s, validsubmission condition' % where, h['validCondition'], h['tasks'])

    for name in module_vars:
        if name not in used_modules:
            findings.warn('module is not used by any task', name)
    for taskid in task_modules:
        if taskid not in used_tasks:
            findings.warn('task is not part of any HIT', taskid)


def check(path):
    """Returns the Findings for one survey XML file."""
    from controllers import SurveyError, XMLTaskController
    from database import Database
    from models import XMLTask
    findings = Findings()
    try:
        xmltask = XMLTask(path)
        modules, tasks, hits = list(xmltask.get_modules()), list(xmltask.get_tasks()), list(xmltask.get_hits())
        sets = list(xmltask.get_sets())
    except Exception as x:
        findings.error('the file cannot be read', '%s: %s' % (type(x).__name__, x))
        return findings

    for label, values in (('task', [t['taskid'] for t in tasks]), ('HIT', [h['hitid'] for h in hits])):
        for value in _duplicates(values):
            findings.error('%s id is defined more than once' % label, repr(value))
    if xmltask.documents is not None:
        names = [d.find('name').text.strip() for d in xmltask.documents.iter('document')]
        for value in _duplicates(names):
            findings.warn('document name is defined more than once; only the last one is used', repr(value))
    if findings.errors:
        return findings

    db = Database('sqlite://')
    try:
        XMLTaskController(db).import_survey(xmltask, os.path.basename(path))
    except SurveyError as x:
        findings.error('the upload would fail', str(x))
        return findings
    except Exception as x:
        findings.error('the upload would fail', '%s: %s' % (type(x).__name__, str(x).splitlines()[0]))
        return findings
    finally:
        db.dispose()
    check_references(modules, tasks, hits, sets, findings)
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='+', help='survey XML files')
    args = parser.parse_args()
    failed = False
    for path in args.files:
        findings = check(path)
        print('%-8s %s' % ('ERROR' if findings.errors else 'WARNING' if findings.warnings else 'OK', path))
        for line in list(findings.lines(findings.errors, 'error')) + list(findings.lines(findings.warnings, 'warning')):
            print('   ' + line)
        failed = failed or bool(findings.errors)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
