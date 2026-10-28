"""SQLite lifecycle and ordered transactional migrations."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import re
import threading

SCHEMA_VERSION = 5

class PersistenceError(RuntimeError):
    pass

class Conflict(PersistenceError):
    pass

class Missing(PersistenceError):
    pass

class Corrupt(PersistenceError):
    pass


def secure_path(path: Path):
    """Reject existing symlinks and Windows junction/reparse components."""
    path = Path(path).absolute()
    for component in [*reversed(path.parents), path]:
        if component.exists() or component.is_symlink():
            stat = component.lstat()
            if component.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
                raise PersistenceError('Storage path contains an unsafe link.')
    return path.resolve()

MIGRATIONS = {1:(
    "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE meetings (meeting_id TEXT PRIMARY KEY COLLATE NOCASE, title TEXT NOT NULL, original_filename TEXT NOT NULL, created_at TEXT NOT NULL, status_json TEXT NOT NULL, audio_json TEXT)",
    "CREATE TABLE files (file_id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), kind TEXT NOT NULL CHECK(kind IN ('original','processed','exports')), relative_path TEXT NOT NULL UNIQUE, byte_size INTEGER NOT NULL CHECK(byte_size>0), sha256 TEXT NOT NULL CHECK(length(sha256)=64))",
    "CREATE UNIQUE INDEX one_original ON files(meeting_id) WHERE kind='original'",
    "CREATE TABLE results (meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), kind TEXT NOT NULL CHECK(kind IN ('transcript','summary','vad','words','speaker')), revision INTEGER NOT NULL CHECK(revision>0), payload_json TEXT NOT NULL, PRIMARY KEY(meeting_id,kind,revision))",
    "CREATE TABLE current_results (meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), kind TEXT NOT NULL CHECK(kind IN ('transcript','summary','vad','words','speaker')), revision INTEGER NOT NULL, PRIMARY KEY(meeting_id,kind), FOREIGN KEY(meeting_id,kind,revision) REFERENCES results(meeting_id,kind,revision))",
    "CREATE INDEX meeting_order ON meetings(created_at DESC, meeting_id ASC)",
),2:(
    "CREATE TABLE audio_jobs (meeting_id TEXT PRIMARY KEY REFERENCES meetings(meeting_id), token TEXT, owner_pid INTEGER, owner_stamp TEXT, lease_until REAL, state TEXT NOT NULL CHECK(state IN ('queued','processing','prepared','failed')))",
    "CREATE TABLE normalized_audio (meeting_id TEXT PRIMARY KEY REFERENCES meetings(meeting_id), file_id TEXT NOT NULL UNIQUE REFERENCES files(file_id), metadata_json TEXT NOT NULL)",
),3:(
    "CREATE TABLE demo_provenance (meeting_id TEXT PRIMARY KEY REFERENCES meetings(meeting_id), generator TEXT NOT NULL)",
    "CREATE TABLE pipeline_jobs (job_id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), request_key TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('full','summary')), state TEXT NOT NULL CHECK(state IN ('processing','paused','failed','completed')), token TEXT, owner_pid INTEGER, owner_stamp TEXT, input_hash TEXT NOT NULL, versions_json TEXT NOT NULL, expected_transcript INTEGER, expected_summary INTEGER, target_revision INTEGER NOT NULL, stage TEXT NOT NULL, UNIQUE(meeting_id,request_key,mode))",
    "CREATE UNIQUE INDEX one_pipeline_owner ON pipeline_jobs(meeting_id) WHERE state='processing'",
    "CREATE TABLE pipeline_checkpoints (job_id TEXT NOT NULL REFERENCES pipeline_jobs(job_id), stage TEXT NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY(job_id,stage))",
),4:(
    "CREATE TABLE model_queue (meeting_id TEXT PRIMARY KEY REFERENCES meetings(meeting_id), request_key TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('queued','running','completed','failed','cancelled')), token TEXT, owner_pid INTEGER, owner_stamp TEXT, child_pid INTEGER, child_stamp TEXT, launch_allowed INTEGER NOT NULL DEFAULT 0 CHECK(launch_allowed IN (0,1)), cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)))",
    "CREATE UNIQUE INDEX one_model_worker ON model_queue(state) WHERE state='running'",
    "CREATE TABLE model_workers (token TEXT PRIMARY KEY, pid INTEGER, stamp TEXT, owner_pid INTEGER NOT NULL, owner_stamp TEXT NOT NULL, started_unix REAL NOT NULL, launch_allowed INTEGER NOT NULL DEFAULT 0 CHECK(launch_allowed IN (0,1)))",
    "CREATE TABLE model_gpu_leases (queue_token TEXT PRIMARY KEY REFERENCES model_workers(token), pid INTEGER NOT NULL, stamp TEXT NOT NULL, lease_token TEXT NOT NULL, device INTEGER NOT NULL, inode INTEGER NOT NULL)",
),5:(
    "CREATE TABLE summary_tasks (task_id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), job_id TEXT UNIQUE REFERENCES pipeline_jobs(job_id), token TEXT, state TEXT NOT NULL CHECK(state IN ('starting','running','completed','failed','cancelled')), owner_pid INTEGER NOT NULL, owner_stamp TEXT NOT NULL, child_pid INTEGER, child_stamp TEXT, launch_allowed INTEGER NOT NULL DEFAULT 0 CHECK(launch_allowed IN (0,1)), cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)), slot INTEGER NOT NULL DEFAULT 1 CHECK(slot=1))",
    "CREATE UNIQUE INDEX one_summary_retry ON summary_tasks(slot) WHERE state IN ('starting','running')",
    "CREATE TABLE summary_calls (slot INTEGER PRIMARY KEY CHECK(slot=1), token TEXT NOT NULL, meeting_id TEXT NOT NULL REFERENCES meetings(meeting_id), owner_pid INTEGER NOT NULL, owner_stamp TEXT NOT NULL)",
)}

class Database:
    def __init__(self, path: Path):
        self.path = secure_path(path)
        self.lock = threading.RLock()
        self.connection = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            secure_path(self.path)
            self.connection = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute('PRAGMA foreign_keys=ON')
            self.connection.execute('PRAGMA busy_timeout=10000')
            with self.transaction() as c:
                version = c.execute('PRAGMA user_version').fetchone()[0]
                if version < 0 or version > SCHEMA_VERSION:
                    raise PersistenceError('Unsupported database schema version.')
                if version == 0 and c.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
                    raise PersistenceError('Unversioned nonempty database is not supported.')
                for target in range(version+1, SCHEMA_VERSION+1):
                    for statement in MIGRATIONS[target]:
                        c.execute(statement)  # executescript would implicitly commit
                    c.execute(f'PRAGMA user_version={target}')
                self.validate_schema(c)
        except Exception:
            self.close()
            raise PersistenceError('Database initialization failed; check path and schema version.') from None

    @contextmanager
    def transaction(self):
        with self.lock:
            if self.connection is None:
                raise PersistenceError('Database is closed.')
            self.connection.execute('BEGIN IMMEDIATE')
            try:
                yield self.connection
                self.connection.execute('COMMIT')
            except BaseException:
                self.connection.execute('ROLLBACK')
                raise

    @contextmanager
    def read(self):
        with self.lock:
            if self.connection is None:
                raise PersistenceError('Database is closed.')
            # Snapshot keeps pointers/status/results consistent across other processes.
            self.connection.execute('BEGIN')
            try:
                yield self.connection
                self.connection.execute('COMMIT')
            except BaseException:
                self.connection.execute('ROLLBACK')
                raise

    def validate_schema(self,c):
        if c.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
            raise PersistenceError('Foreign keys are disabled.')
        for statement in [s for version in range(1,SCHEMA_VERSION+1) for s in MIGRATIONS[version]]:
            kind,name=re.match(r'CREATE (?:UNIQUE )?(TABLE|INDEX) (\w+)',statement).groups()
            row=c.execute('SELECT sql FROM sqlite_master WHERE type=? AND name=?',(kind.lower(),name)).fetchone()
            normalize=lambda sql:sql.strip().removesuffix(';').rstrip()
            if row is None or normalize(row[0])!=normalize(statement):
                raise PersistenceError('Database schema is incomplete or unsupported.')
        if c.execute('PRAGMA foreign_key_check').fetchone():
            raise PersistenceError('Database references are inconsistent.')

    def ready(self):
        try:
            with self.read() as c:
                self.validate_schema(c)
                return c.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION
        except (sqlite3.Error, PersistenceError):
            return False

    def close(self):
        with self.lock:
            if self.connection is not None:
                self.connection.close()
                self.connection = None
