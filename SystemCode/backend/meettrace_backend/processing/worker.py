"""Private subprocess entry point. Never selected by an HTTP payload."""
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time


def parent_guard(parent):
    if sys.platform.startswith('linux'):
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)
        if os.getppid() != parent:
            raise RuntimeError('Supervisor exited.')
    elif os.name != 'nt':
        raise RuntimeError('Unsupported worker platform.')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    database = None
    protocol_fd = None
    try:
        # Third-party libraries cannot fill the small probe protocol pipe. Only
        # our fixed readiness acknowledgment uses its duplicated descriptor.
        protocol_fd = os.dup(1)
        with open(os.devnull, 'w') as quiet:
            os.dup2(quiet.fileno(), 1)
        probe = argv[0] == '--probe'
        # Both modes carry repository-owned config and supervisor identity.
        raw, parent_text, parent_stamp, database_path = argv[1:5]
        parent = int(parent_text)
        parent_guard(parent)
        from ..audio.runner import AudioRunner, process_stamp
        from ..persistence import Database, Repository, FileStore
        from ..pipeline import Pipeline
        from ..pipeline.contracts import Context
        from .config import ModelServiceConfig
        from .services import preflight, create_model_services, close_model_services
        config = ModelServiceConfig.from_dict(json.loads(raw))
        if not config.enabled or process_stamp(parent) != parent_stamp:
            return 1
        database = Database(Path(database_path))
        stop = threading.Event()
        # SIGTERM gives callbacks an opportunity on POSIX. The supervisor still
        # enforces a bounded hard kill when a native callback does not return.
        if os.name != 'nt':
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        context = Context(stop, time.monotonic() + (120 if probe else config.job_timeout))
        token = argv[5]
        while True:
            context.check()
            if process_stamp(parent) != parent_stamp:
                return 1
            with database.transaction() as c:
                owned = c.execute('SELECT * FROM model_workers WHERE token=?', (token,)).fetchone()
                if owned is None or owned['owner_pid'] != parent or owned['owner_stamp'] != parent_stamp or owned['pid'] is not None:
                    return 1
                if owned['launch_allowed']:
                    c.execute('UPDATE model_workers SET pid=?,stamp=? WHERE token=?', (os.getpid(), process_stamp(os.getpid()), token))
                    if not probe:
                        mid = argv[7]
                        row = c.execute('SELECT * FROM model_queue WHERE meeting_id=?', (mid,)).fetchone()
                        if row is None or row['state'] != 'running' or row['token'] != token or row['cancel_requested']:
                            return 1
                        c.execute('UPDATE model_queue SET child_pid=?,child_stamp=? WHERE meeting_id=? AND token=?',
                                  (os.getpid(), process_stamp(os.getpid()), mid, token))
                    break
            stop.wait(.02)
        if probe:
            preflight(config, context)
            os.write(protocol_fd, b'{"ready":true}\n')
            return 0
        storage, mid = argv[6:8]
        # Child waits until its parent has assigned the process tree to a Job.
        # No model imports or allocations before ownership and launch are valid.
        while True:
            context.check()
            if process_stamp(parent) != parent_stamp:
                return 1
            with database.transaction() as c:
                row = c.execute('SELECT * FROM model_queue WHERE meeting_id=?', (mid,)).fetchone()
                if row is None or row['state'] != 'running' or row['token'] != token or row['owner_pid'] != parent or row['owner_stamp'] != parent_stamp or row['cancel_requested']:
                    return 1
                if row['launch_allowed']:
                    c.execute('UPDATE model_queue SET child_pid=?,child_stamp=? WHERE meeting_id=? AND token=?',
                              (os.getpid(), process_stamp(os.getpid()), mid, token))
                    request_key = row['request_key']
                    break
            stop.wait(.02)
        repository = Repository(database)
        # Access normalized audio using existing validation methods, without
        # constructing/starting another audio runner or reconciling all files.
        files = object.__new__(FileStore)
        from ..persistence.database import secure_path
        files.root = secure_path(Path(storage)); files.repository = repository; files.db = database
        audio = object.__new__(AudioRunner)
        audio.repository = repository; audio.db = database; audio.files = files
        audio.logger = logging.getLogger('meettrace-model-worker')
        audio.logger.addHandler(logging.NullHandler())
        audio.logger.propagate = False
        from ..summary.config import SummaryServiceConfig
        from ..summary.calls import SerializedSummary
        from dataclasses import replace
        summary_config = SummaryServiceConfig.from_dict(json.loads(argv[8])) if len(argv)>8 else SummaryServiceConfig()
        services = create_model_services(config, context, summary_config=summary_config) if summary_config.enabled else create_model_services(config, context)
        if services.summary is not None and summary_config.enabled:
            services = replace(services, summary=SerializedSummary(database, services.summary, summary_config.timeout_seconds))
        try:
            context.check()
            Pipeline(repository, audio, services, timeout=max(.001, context.deadline - time.monotonic()),
                     max_timeout=21600, stop=stop).run(mid, request_key=request_key)
        finally:
            close_model_services(services)
        return 0
    except BaseException:
        # No paths, model output, original exception or traceback crosses IPC.
        return 1
    finally:
        if database is not None:
            database.close()
        if protocol_fd is not None:
            os.close(protocol_fd)


if __name__ == '__main__':
    raise SystemExit(main())
