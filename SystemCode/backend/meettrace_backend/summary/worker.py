"""Summary-only child: no speech model configuration, assets or GPU imports."""
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    db = None
    token = None
    try:
        from ..processing.worker import parent_guard
        from ..audio.runner import process_stamp
        from ..persistence import Database, Repository
        from ..pipeline.summary import SummaryPipeline
        from ..pipeline.store import ACTIVE, LOCK, Store
        from ..pipeline.contracts import Context
        from .config import SummaryServiceConfig
        from .runtime import create_deferred_summary_service
        from .calls import SerializedSummary
        raw, parent_text, parent_stamp, database_path, task_id = argv[1:6]
        parent = int(parent_text)
        parent_guard(parent)
        config = SummaryServiceConfig.from_dict(json.loads(raw))
        if not config.enabled or process_stamp(parent) != parent_stamp:
            return 1
        db = Database(Path(database_path)); repo = Repository(db)
        stop = threading.Event()
        if os.name != 'nt':
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        context = Context(stop, time.monotonic()+config.timeout_seconds)
        with db.transaction() as c:
            task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
            if task is None or task['state'] != 'starting' or task['owner_pid'] != parent or task['owner_stamp'] != parent_stamp or task['cancel_requested'] or task['child_pid'] is not None:
                return 1
            token = task['token']
            if token is None:
                return 1
            c.execute('UPDATE summary_tasks SET child_pid=?,child_stamp=? WHERE task_id=?', (os.getpid(), process_stamp(os.getpid()), task_id))
        with LOCK:
            ACTIVE.add(token)
        while True:
            context.check()
            if process_stamp(parent) != parent_stamp:
                return 1
            with db.read() as c:
                task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                if task is None or task['cancel_requested'] or task['state'] not in ('starting','running'):
                    return 1
                if task['launch_allowed']:
                    job = dict(c.execute('SELECT * FROM pipeline_jobs WHERE job_id=?', (task['job_id'],)).fetchone())
                    break
            stop.wait(.02)
        service = SerializedSummary(db, create_deferred_summary_service(config), config.timeout_seconds)
        pipeline = SummaryPipeline(repo, config.version, service, timeout=max(.001, context.deadline-time.monotonic()), stop=stop)
        recording, fingerprint = pipeline._input(task['meeting_id'])
        if fingerprint != job['input_hash'] or job['versions_json'] != json.dumps({'summary':config.version}, sort_keys=True):
            return 1
        with db.read() as c:
            pipeline.store.owns(c, job, token)
        pipeline.finish_summary(job, token, recording)
        return 0
    except BaseException:
        return 1
    finally:
        if token is not None:
            Store.release_local(token)
        if db is not None:
            db.close()


if __name__ == '__main__':
    raise SystemExit(main())
