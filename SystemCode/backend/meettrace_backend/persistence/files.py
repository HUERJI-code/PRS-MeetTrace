"""Bounded immutable file publication serialized with SQLite writes/recovery."""
from contextlib import contextmanager, nullcontext
import hashlib
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4
from .database import secure_path, PersistenceError, Conflict, Missing, Corrupt
from .repository import identifier

KINDS = {'original','processed','exports'}
SERVER_FILE = re.compile(r'(?:[a-f0-9]{32}\.bin|\.part_[a-f0-9]{32})\Z')

class FileStore:
    def __init__(self, root, repository):
        self.root = secure_path(root)
        self.repository = repository
        self.db = repository.db
        with self.db.transaction() as c:
            root_identity=hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()
            bound=c.execute("SELECT value FROM metadata WHERE key='storage_root'").fetchone()
            if bound is not None and bound[0]!=root_identity:
                raise PersistenceError('Database is bound to a different storage root.')
            if bound is None:
                c.execute("INSERT INTO metadata VALUES('storage_root',?)",(root_identity,))
            self.root.mkdir(parents=True,exist_ok=True)
            marker = secure_path(self.root/'.owner')
            ownership = hashlib.sha256(os.path.normcase(str(self.db.path)).encode()).hexdigest()
            if marker.exists():
                if marker.read_text(encoding='ascii')!=ownership:
                    raise PersistenceError('Storage is owned by another database location.')
            else:
                # Refuse adoption of unknown pre-existing files/directories.
                if any(self.root.iterdir()):
                    raise PersistenceError('Unowned nonempty storage cannot be adopted.')
                with marker.open('x',encoding='ascii') as file:
                    file.write(ownership);file.flush();os.fsync(file.fileno())
            self._reconcile(c)

    def _path(self, relative):
        path = secure_path(self.root / relative)
        if not path.is_relative_to(self.root):
            raise PersistenceError('File path leaves storage.')
        return path

    def _directory(self,c,meeting_id,kind):
        identifier(meeting_id)
        self.repository._meeting(c,meeting_id)
        if kind not in KINDS:
            raise ValueError('Invalid artifact kind.')
        meeting = self._path(meeting_id)
        meeting.mkdir(exist_ok=True)
        for name in sorted(KINDS):
            self._path(Path(meeting_id)/name).mkdir(exist_ok=True)
        return self._path(Path(meeting_id)/kind)

    def save_file(self,meeting_id,kind,source,*,max_bytes=209715200,_connection=None):
        if type(max_bytes) is not int or not 1<=max_bytes<=209715200:
            raise ValueError('Invalid file byte limit.')
        temporary = published = None
        try:
            # Includes the entire write/publication/registration: startup recovery
            # cannot mistake a concurrent active writer's file for an orphan.
            with (self.db.transaction() if _connection is None else nullcontext(_connection)) as c:
                directory=self._directory(c,meeting_id,kind)
                if kind=='original' and c.execute("SELECT 1 FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone():
                    raise Conflict('Original file is immutable.')
                token=uuid4().hex
                candidate=secure_path(directory/('.part_'+token))
                final=secure_path(directory/(token+'.bin'))
                digest=hashlib.sha256();size=0
                with candidate.open('xb') as file:
                    temporary=candidate  # ownership begins only after exclusive create succeeds
                    while True:
                        block=source.read(min(65536,max_bytes-size+1))
                        if not isinstance(block,bytes):
                            raise ValueError('Binary input required.')
                        if not block:
                            break
                        size+=len(block)
                        if size>max_bytes:
                            raise ValueError('File byte limit exceeded.')
                        digest.update(block);file.write(block)
                    if size==0:
                        raise ValueError('Empty file is invalid.')
                    file.flush();os.fsync(file.fileno())
                # Hard-link publication is same-filesystem and fails if destination
                # exists. Never os.replace an immutable pre-existing file.
                os.link(temporary,final)
                published=final
                temporary.unlink();temporary=None
                record={'file_id':'file_'+token,'meeting_id':meeting_id,'kind':kind,
                        'relative_path':final.relative_to(self.root).as_posix(),'byte_size':size,'sha256':digest.hexdigest()}
                c.execute('INSERT INTO files VALUES(:file_id,:meeting_id,:kind,:relative_path,:byte_size,:sha256)',record)
            return record
        except BaseException:
            # Only exact paths created by this invocation; never glob/delete folders.
            for path in (temporary,published):
                if path is not None:
                    secure_path(path).unlink(missing_ok=True)
            raise

    def _validate_record(self,record):
        identifier(record['meeting_id'])
        token=record['file_id'].removeprefix('file_')
        expected=f"{record['meeting_id']}/{record['kind']}/{token}.bin"
        if record['kind'] not in KINDS or not re.fullmatch('[a-f0-9]{32}',token) or record['relative_path']!=expected:
            raise Corrupt('Stored file path is invalid.')
        path=self._path(record['relative_path'])
        try:
            digest=hashlib.sha256();size=0
            with path.open('rb') as file:
                for block in iter(lambda:file.read(65536),b''):
                    digest.update(block);size+=len(block)
            if size!=record['byte_size'] or digest.hexdigest()!=record['sha256']:
                raise Corrupt('Stored file content failed integrity validation.')
        except OSError:
            raise Corrupt('Registered file is missing or unreadable.') from None
        return path

    def get_file(self,meeting_id,file_id):
        identifier(meeting_id);identifier(file_id)
        with self.db.read() as c:
            self.repository._meeting(c,meeting_id)
            row=c.execute('SELECT * FROM files WHERE file_id=? AND meeting_id=?',(file_id,meeting_id)).fetchone()
            if row is None:
                raise Missing('File does not exist in this meeting.')
            record=dict(row)
            self._validate_record(record)
            return record

    @contextmanager
    def open_file(self,meeting_id,file_id):
        record=self.get_file(meeting_id,file_id)
        path=self._path(record['relative_path'])
        with path.open('rb') as file:
            yield file

    def _reconcile(self,c):
        registered={r['relative_path']:dict(r) for r in c.execute('SELECT * FROM files')}
        for record in registered.values():
            self._validate_record(record)
        removed=[]
        for meeting in self.root.iterdir():
            if meeting.name=='.owner':
                continue
            secure_path(meeting)
            if not meeting.is_dir():
                continue
            try:
                identifier(meeting.name)
            except ValueError:
                continue
            for kind in KINDS:
                directory=secure_path(meeting/kind)
                if not directory.exists():
                    continue
                for path in directory.iterdir():
                    secure_path(path)
                    relative=path.relative_to(self.root).as_posix()
                    if path.is_file() and SERVER_FILE.fullmatch(path.name) and relative not in registered:
                        path.unlink();removed.append(relative)
        return removed

    def reconcile(self):
        with self.db.transaction() as c:
            return self._reconcile(c)

    def create_uploaded(self,title,original_filename,source,*,max_bytes=209715200,_demo_generator=None):
        """One SQL transaction creates meeting + original file registration."""
        meeting_id='mt_'+uuid4().hex
        record=None;owned_directory=False
        try:
            with self.db.transaction() as c:
                status=self.repository._insert_meeting(c,title,original_filename,meeting_id)
                if _demo_generator is not None:
                    if _demo_generator != 'synthetic-pcm-demo-v1':
                        raise ValueError('Unknown explicit demo generator.')
                    c.execute('INSERT INTO demo_provenance VALUES(?,?)',(meeting_id,_demo_generator))
                owned_directory=not self._path(meeting_id).exists()
                record=self.save_file(meeting_id,'original',source,max_bytes=max_bytes,_connection=c)
            return meeting_id,status
        except BaseException:
            if record is not None:
                self._path(record['relative_path']).unlink(missing_ok=True)
            if owned_directory:
                for kind in KINDS:
                    try:self._path(Path(meeting_id)/kind).rmdir()
                    except OSError:pass
                try:self._path(meeting_id).rmdir()
                except OSError:pass
            raise
