import uuid
from models import CHIT
import datetime
from helpers import utcnow
from sqlalchemy import delete, exists, func, select, update
from database import completed_hits, hit_exclusions, hit_loads, hits, modules, mturk_connection, pending_extra_assignments, tasks

def _completed(valid) :
    return exists().where(completed_hits.c.hitid == hits.c.hitid, completed_hits.c.valid.is_(valid))

def _available_hit(exclusions, *criteria) :
    """First HIT (in upload order) without a valid completion that does not exclude the given HITs."""
    query = select(hits.c.hitid).where(~_completed(True), *criteria)
    if exclusions :
        query = query.where(~exists().where(hit_exclusions.c.hitid == hits.c.hitid,
                                            hit_exclusions.c.excluded_hitid.in_(exclusions)))
    return query.order_by(hits.c.id).limit(1)

class CHITController(object):
    def __init__(self, db):
        self.db = db
    def create(self, d):
        chit = CHIT.deserialize(d)
        with self.db.write() as conn :
            conn.execute(hits.insert().values(hitid=chit.hitid,
                                              tasks=chit.tasks,
                                              taskconditions=chit.taskconditions,
                                              valid_condition=chit.validCondition,
                                              invalid_retries=chit.invalidRetries,
                                              num_extra_assignments=chit.num_extra_assignments))
            exclusions = list(dict.fromkeys(chit.exclusions))
            if exclusions :
                conn.execute(hit_exclusions.insert(), [{'hitid' : chit.hitid, 'excluded_hitid' : e} for e in exclusions])
            completed = ([dict(h, valid=True) for h in chit.completed_hits] +
                         [dict(h, valid=False) for h in chit.completed_hits_validation_notpassed])
            if completed :
                conn.execute(completed_hits.insert(), [{'hitid' : chit.hitid, 'worker_id' : h['worker_id'],
                                                        'turk_verify_code' : h['turk_verify_code'], 'valid' : h['valid']}
                                                       for h in completed])
            if chit.pending_extra_assignments :
                conn.execute(pending_extra_assignments.insert(), [{'hitid' : chit.hitid, 'created_at' : t}
                                                                  for t in chit.pending_extra_assignments])
        return chit
    def get_chit_by_id(self, hitid):
        with self.db.read() as conn :
            row = conn.execute(select(hits).where(hits.c.hitid == hitid)).first()
            if row is None :
                return None
            exclusions = list(conn.scalars(select(hit_exclusions.c.excluded_hitid).where(hit_exclusions.c.hitid == hitid)))
            completed = conn.execute(select(completed_hits.c.worker_id, completed_hits.c.turk_verify_code, completed_hits.c.valid)
                                     .where(completed_hits.c.hitid == hitid).order_by(completed_hits.c.id)).all()
            pending = list(conn.scalars(select(pending_extra_assignments.c.created_at)
                                        .where(pending_extra_assignments.c.hitid == hitid)
                                        .order_by(pending_extra_assignments.c.id)))
        valid = [{'worker_id' : c.worker_id, 'turk_verify_code' : c.turk_verify_code} for c in completed if c.valid]
        invalid = [{'worker_id' : c.worker_id, 'turk_verify_code' : c.turk_verify_code} for c in completed if not c.valid]
        return CHIT(hitid=row.hitid,
                    exclusions=exclusions,
                    tasks=row.tasks,
                    validCondition=row.valid_condition,
                    invalidRetries=row.invalid_retries,
                    taskconditions=row.taskconditions,
                    completed_hits=valid,
                    completed_hits_validation_notpassed=invalid,
                    num_completed_hits=len(valid),
                    num_completed_hits_validation_notpassed=len(invalid),
                    num_extra_assignments=row.num_extra_assignments,
                    num_pending_extra_assignments=len(pending),
                    pending_extra_assignments=pending)
    def has_available_hits(self) :
        with self.db.read() as conn :
            return conn.scalar(_available_hit([])) is not None
    def get_next_chit_id(self, exclusions=[], workerid=None, outstanding_hits=[], stale_hits=[]):
        ct = utcnow()
        min_seconds = 30.0
        with (self.db.write() if workerid else self.db.read()) as conn :
            hitid = conn.scalar(_available_hit(exclusions, hits.c.hitid.not_in(outstanding_hits)))
            if not hitid:
                for sh in stale_hits :
                    if (ct - sh['lastping']).total_seconds() > min_seconds :
                        hitid = conn.scalar(_available_hit(exclusions, hits.c.hitid == sh['hitid']))
                        if hitid :
                            break
            if hitid and workerid :
                conn.execute(hit_loads.insert().values(workerid=workerid, time=utcnow(), hitid=hitid))
        return hitid
    def get_chit_ids(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(hits.c.hitid).order_by(hits.c.id)))
    def get_agg_hit_info(self):
        with self.db.read() as conn :
            num_completed = dict(conn.execute(select(completed_hits.c.valid, func.count())
                                              .group_by(completed_hits.c.valid)).all())
            num_hits, num_extra = conn.execute(select(func.count(), func.coalesce(func.sum(hits.c.num_extra_assignments), 0))
                                               .select_from(hits)).one()
            num_pending = conn.scalar(select(func.count()).select_from(pending_extra_assignments))
            num_tasks = sum(len(t) for t in conn.scalars(select(hits.c.tasks)))
        return {'num_completed_hits' : num_completed.get(True, 0),
                'num_completed_hits_validation_notpassed' : num_completed.get(False, 0),
                'num_extra_assignments' : num_extra,
                'num_pending_extra_assignments' : num_pending,
                'num_hits' : num_hits,
                'num_tasks' : num_tasks}
    def add_completed_hit(self,chit=None, worker_id=None):
        hit_info = {'worker_id' : worker_id,
                    'turk_verify_code' : uuid.uuid4().hex[:16]}
        with self.db.write() as conn :
            conn.execute(completed_hits.insert().values(hitid=chit.hitid, valid=True, **hit_info))
        return hit_info

    def add_completed_hit_validation_notpassed(self,chit=None, worker_id=None):
        hit_info = {'worker_id' : worker_id, 'turk_verify_code' : uuid.uuid4().hex[:16]}
        with self.db.write() as conn :
            invalid_retries = conn.scalar(select(hits.c.invalid_retries).where(hits.c.hitid == chit.hitid).with_for_update())
            num_invalid = conn.scalar(select(func.count()).select_from(completed_hits)
                                      .where(completed_hits.c.hitid == chit.hitid, completed_hits.c.valid.is_(False)))
            if num_invalid < invalid_retries :
                conn.execute(pending_extra_assignments.insert().values(hitid=chit.hitid, created_at=utcnow()))
            conn.execute(completed_hits.insert().values(hitid=chit.hitid, valid=False, **hit_info))
        return hit_info

    def convert_pending_to_extra(self):
        converted=0
        with self.db.write() as conn :
            settings = conn.scalar(select(mturk_connection.c.settings))
            if settings is None:
                return converted
            invalidReplacementIntervalSeconds=int(settings['invalidReplacementIntervalSeconds'])
            cutoff = utcnow() - datetime.timedelta(seconds=invalidReplacementIntervalSeconds)
            expired = pending_extra_assignments.c.created_at < cutoff
            hitids = list(conn.scalars(select(pending_extra_assignments.c.hitid).where(expired).distinct()))
            for hitid in hitids:
                # count what this transaction actually deleted, so a concurrent process cannot convert the same entries
                changes = conn.execute(delete(pending_extra_assignments)
                                       .where(pending_extra_assignments.c.hitid == hitid, expired)).rowcount
                if changes>0:
                    conn.execute(update(hits).where(hits.c.hitid == hitid)
                                 .values(num_extra_assignments=hits.c.num_extra_assignments + changes))
                    converted=converted+changes
        return converted
    def get_completed_hits(self) :
        with self.db.read() as conn :
            return list(conn.scalars(select(hits.c.hitid).where(_completed(True)).order_by(hits.c.id)))
    def _get_workers(self, valid) :
        with self.db.read() as conn :
            return list(conn.scalars(select(completed_hits.c.worker_id).where(completed_hits.c.valid.is_(valid)).distinct()))
    def get_workers_with_completed_hits(self) :
        return self._get_workers(True)
    def get_workers_with_completed_hits_validation_notpassed(self) :
        return self._get_workers(False)
    #max points
    def getMaxBonusPoints(self):
        with self.db.read() as conn :
            task_modules = {r.taskid : r.modules for r in conn.execute(select(tasks.c.taskid, tasks.c.modules))}
            module_points = {r.name : sum(q['bonuspoints'] for q in r.questions)
                             for r in conn.execute(select(modules.c.name, modules.c.questions))}
            hit_tasks = list(conn.scalars(select(hits.c.tasks)))
        maxBonusPoints=0
        for row_tasks in hit_tasks:
            total = sum(module_points[m] for task in row_tasks for m in task_modules.get(task, []))
            if total>maxBonusPoints:
                maxBonusPoints=total
        return maxBonusPoints

    # utility method called by MTurkConnecitonController.make_payments
    @classmethod
    def secret_code_matches(cls, db=None, worker_id=None, secret_code=None):
        with db.read() as conn :
            return bool(conn.scalar(select(exists().where(completed_hits.c.valid.is_(True),
                                                          completed_hits.c.worker_id.in_([worker_id, worker_id.lower()]),
                                                          completed_hits.c.turk_verify_code == secret_code))))
