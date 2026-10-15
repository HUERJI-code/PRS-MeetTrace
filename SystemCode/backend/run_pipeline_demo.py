"""Explicit synthetic demo CLI; HTTP serving remains the existing run.py."""
import argparse
import io
import json
import logging
from pathlib import Path
import sys
import time
from meettrace_backend.audio.runner import AudioRunner
from meettrace_backend.persistence import Database, Repository, FileStore
from meettrace_backend.pipeline import Pipeline
from meettrace_backend.pipeline.demo import mock_services, synthetic_wav
from meettrace_backend.settings import RuntimeSettings


def main(argv=None):
    parser = argparse.ArgumentParser(description='Explicit MOCK pipeline demonstration; never transcribes real speech.')
    parser.add_argument('--database', type=Path, default=Path('Dataset/demo/meettrace.sqlite3'))
    parser.add_argument('--storage', type=Path, default=Path('Dataset/demo/meetings'))
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create', help='Generate fresh synthetic audio and run MOCK services.')
    create.add_argument('--scenario', choices=['success', 'silence', 'processing-failure', 'summary-failure'], default='success')
    retry = sub.add_parser('retry-summary', help='Retry only MOCK summary for an exact saved demo transcript.')
    retry.add_argument('meeting_id')
    retry.add_argument('--transcript-revision', type=int, required=True)
    retry.add_argument('--request-key', required=True)
    args = parser.parse_args(argv)
    database = runner = None
    try:
        settings = RuntimeSettings(database_path=args.database, storage_path=args.storage)
        db_path, storage_path = settings.persistence_paths()
        # Deliberate refusal of production defaults prevents accidental adoption.
        production = RuntimeSettings().persistence_paths()
        if db_path == production[0] or storage_path == production[1]:
            raise ValueError('Demo cannot use default production storage.')
        database = Database(db_path)
        repository = Repository(database)
        files = FileStore(storage_path, repository)
        logger = logging.getLogger('meettrace.explicit_demo')
        logger.addHandler(logging.NullHandler()); logger.propagate = False
        runner = AudioRunner(repository, files, logger)
        if args.command == 'create':
            scenario = args.scenario
            mid, _ = files.create_uploaded('[MOCK] Synthetic pipeline demo', 'synthetic-demo.wav',
                io.BytesIO(synthetic_wav(silence=scenario == 'silence')), _demo_generator='synthetic-pcm-demo-v1')
            deadline = time.monotonic() + 125
            while repository.get_meeting(mid)['audio'] is None:
                if time.monotonic() >= deadline or repository.get_status(mid).status == 'failed' or not runner.available:
                    raise RuntimeError('Demo audio preparation failed.')
                runner.run_one()
                time.sleep(.02)
            status = Pipeline(repository, runner, mock_services(scenario)).run(mid)
        else:
            mid = args.meeting_id
            status = Pipeline(repository, runner, mock_services()).retry_summary(mid, args.transcript_revision, request_key=args.request_key)
        print(json.dumps({'is_demo': True, 'meeting_id': mid, 'processing': status.model_dump(mode='json')}, ensure_ascii=False))
        return 0
    except Exception:
        print('MeetTrace demo failed: check explicit demo storage, provenance, request key and current revision.', file=sys.stderr)
        return 1
    finally:
        if runner is not None:
            runner.close()
        if database is not None:
            database.close()


if __name__ == '__main__':
    raise SystemExit(main())
