"""A single audio-preparation runner, not a model/pipeline queue."""
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import wave
from uuid import uuid4
from meettrace_contracts import AudioRecord, ProcessingStatus, ErrorResponse
from .decoder import AudioFailure, decoder_available
from .process import execute_decode
from .types import PreparedAudio

MESSAGES={'unsupported_audio':'Actual audio format, streams or encoding are unsupported.','duration_exceeded':'Actual audio duration exceeds the limit.','audio_decode_failed':'Audio preparation failed.'}


ACTIVE=set()
ACTIVE_LOCK=threading.Lock()

def process_stamp(pid):
    if type(pid) is not int or pid<=0:return None
    if sys.platform=='win32':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        class FileTime(ctypes.Structure):_fields_=[('low',wintypes.DWORD),('high',wintypes.DWORD)]
        kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(FileTime)]*4)]
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return None
        try:
            code=wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle,ctypes.byref(code)) or code.value!=259:return None
            values=[FileTime() for i in range(4)]
            if not kernel.GetProcessTimes(handle,*[ctypes.byref(v) for v in values]):return None
            return str((values[0].high<<32)|values[0].low)
        finally:kernel.CloseHandle(handle)
    try:
        if not sys.platform.startswith('linux'):return None
        os.kill(pid,0)
        stat=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        if stat[0]=='Z':return None
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        return boot+':'+stat[19]
    except (OSError,IndexError):return None

def process_alive(pid):return process_stamp(pid) is not None

def validate_normalized(path,metadata):
    if path.stat().st_size!=44+metadata.normalized_samples*2:raise AudioFailure('audio_decode_failed')
    with wave.open(str(path),'rb') as file:
        if (file.getframerate(),file.getnchannels(),file.getsampwidth(),file.getnframes(),file.getcomptype())!=(16000,1,2,metadata.normalized_samples,'NONE'):
            raise AudioFailure('audio_decode_failed')
        remaining=metadata.normalized_samples
        while remaining:
            data=file.readframes(min(remaining,32768))
            if not data or len(data)%2:raise AudioFailure('audio_decode_failed')
            remaining-=len(data)//2

class AudioRunner:
    def __init__(self,repository,files,logger,*,timeout=120.0):
        self.repository=repository;self.files=files;self.db=repository.db;self.logger=logger
        self.timeout=timeout;self.stop=threading.Event();self.thread=None
        self.available=(sys.platform=='win32' or sys.platform.startswith('linux')) and process_stamp(os.getpid()) is not None and decoder_available()
        if not 0<timeout<=120:raise ValueError("Audio timeout must be within 120 seconds.")
        self.work_root=files._path('.audio_work');self.work_root.mkdir(exist_ok=True)
        with self.db.transaction() as c:
            self._recover_and_seed(c)
            protected={row[0] for row in c.execute("SELECT token FROM audio_jobs WHERE state='processing'") if row[0]}
            for path in self.work_root.iterdir():
                if not re.fullmatch('[a-f0-9]{32}',path.name) or path.name in protected:continue
                path=self.files._path(Path('.audio_work')/path.name)
                if path.is_dir():
                    entries=list(path.iterdir())
                    if all(entry.name=='normalized.wav' for entry in entries):
                        for entry in entries:self.files._path(Path('.audio_work')/path.name/entry.name).unlink()
                        path.rmdir()

    def _recover_and_seed(self,c):
        for row in c.execute("SELECT meeting_id,status_json,audio_json FROM meetings WHERE EXISTS(SELECT 1 FROM files WHERE files.meeting_id=meetings.meeting_id AND kind='original')").fetchall():
            status=ProcessingStatus.model_validate_json(row['status_json'])
            if row['audio_json'] is None and status.stage in ('upload','audio') and status.status in ('queued','processing'):
                c.execute("INSERT OR IGNORE INTO audio_jobs(meeting_id,state) VALUES(?,'queued')",(row['meeting_id'],))
        for row in c.execute("SELECT * FROM audio_jobs WHERE state='processing'").fetchall():
            stamp=process_stamp(row['owner_pid'])
            with ACTIVE_LOCK:inactive_here=row['owner_pid']==os.getpid() and row['token'] not in ACTIVE
            # Expired lease alone cannot steal work from a live process. Process
            # creation stamps fence PID reuse; same-process claims track active tokens.
            if stamp is None or stamp!=row['owner_stamp'] or inactive_here:
                c.execute("UPDATE audio_jobs SET state='queued',token=NULL,owner_pid=NULL,owner_stamp=NULL,lease_until=NULL WHERE meeting_id=?",(row['meeting_id'],))

    def _claim(self):
        token=None
        try:
            with self.db.transaction() as c:
                self._recover_and_seed(c)
                if c.execute("SELECT 1 FROM audio_jobs WHERE state='processing' LIMIT 1").fetchone():return None
                rows=c.execute("SELECT j.meeting_id,m.status_json,m.audio_json FROM audio_jobs j JOIN meetings m ON m.meeting_id=j.meeting_id WHERE j.state='queued' AND EXISTS(SELECT 1 FROM files WHERE files.meeting_id=m.meeting_id AND kind='original') ORDER BY m.created_at,m.meeting_id").fetchall()
                for row in rows:
                    status=ProcessingStatus.model_validate_json(row['status_json'])
                    if row['audio_json'] is not None or status.stage not in ('upload','audio') or status.status not in ('queued','processing') or status.transcript_revision is not None:
                        c.execute("UPDATE audio_jobs SET state='prepared' WHERE meeting_id=?",(row['meeting_id'],));continue
                    token=uuid4().hex
                    c.execute("UPDATE audio_jobs SET state='processing',token=?,owner_pid=?,owner_stamp=?,lease_until=? WHERE meeting_id=?",(token,os.getpid(),process_stamp(os.getpid()),time.time()+self.timeout+30,row['meeting_id']))
                    status.status='processing';status.stage='audio'
                    self.repository._save_status(c,status)
                    with ACTIVE_LOCK:ACTIVE.add(token)
                    return row['meeting_id'],token
            return None

        except BaseException:
            with ACTIVE_LOCK:ACTIVE.discard(token)
            raise

    def _owns(self,c,meeting_id,token):
        row=c.execute('SELECT * FROM audio_jobs WHERE meeting_id=?',(meeting_id,)).fetchone()
        if row is None or row['state']!='processing' or row['token']!=token:return False
        status=self.repository._status(c,meeting_id)
        raw=self.repository._meeting(c,meeting_id)
        return status.stage=='audio' and status.status=='processing' and status.transcript_revision is None and raw['audio_json'] is None

    def _release(self,meeting_id,token):
        with self.db.transaction() as c:
            if self._owns(c,meeting_id,token):
                c.execute("UPDATE audio_jobs SET state='queued',token=NULL,owner_pid=NULL,owner_stamp=NULL,lease_until=NULL WHERE meeting_id=?",(meeting_id,))
                status=self.repository._status(c,meeting_id);status.status='queued';status.stage='audio';self.repository._save_status(c,status)

    def _failed(self,meeting_id,token,code):
        with self.db.transaction() as c:
            if self._owns(c,meeting_id,token):
                status=self.repository._status(c,meeting_id)
                values=status.model_dump();values.update(status='failed',error=ErrorResponse(code=code,message=MESSAGES[code]).model_dump())
                self.repository._save_status(c,ProcessingStatus.model_validate(values))
                c.execute("UPDATE audio_jobs SET state='failed',token=NULL,owner_pid=NULL,owner_stamp=NULL,lease_until=NULL WHERE meeting_id=?",(meeting_id,))

    def _prepared(self,meeting_id,token,output,metadata):
        record=None
        try:
            with self.db.transaction() as c:
                if not self._owns(c,meeting_id,token):return False
                validate_normalized(output,metadata)
                raw=self.repository._meeting(c,meeting_id)
                original=c.execute("SELECT * FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone()
                audio=AudioRecord(meeting_id=meeting_id,title=raw['title'],original_filename=raw['original_filename'],format=metadata.format,
                    upload_bytes=original['byte_size'],duration_sec=metadata.duration_sec,original_sample_rate_hz=metadata.original_sample_rate_hz,
                    original_channels=metadata.original_channels,audio_url=f'/api/v1/meetings/{meeting_id}/audio',
                    is_demo=c.execute('SELECT 1 FROM demo_provenance WHERE meeting_id=?',(meeting_id,)).fetchone() is not None)
                with output.open('rb') as file:
                    record=self.files.save_file(meeting_id,'processed',file,_connection=c)
                c.execute('INSERT INTO normalized_audio VALUES(?,?,?)',(meeting_id,record['file_id'],metadata.model_dump_json()))
                c.execute('UPDATE meetings SET audio_json=? WHERE meeting_id=?',(audio.model_dump_json(),meeting_id))
                status=self.repository._status(c,meeting_id);status.stage='vad';status.status='queued'
                self.repository._save_status(c,status)
                c.execute("UPDATE audio_jobs SET state='prepared',token=NULL,owner_pid=NULL,owner_stamp=NULL,lease_until=NULL WHERE meeting_id=?",(meeting_id,))
            return True
        except BaseException:
            if record is not None:self.files._path(record['relative_path']).unlink(missing_ok=True)
            raise

    def run_one(self):
        if not self.available or self.stop.is_set():return False
        claim=self._claim()
        if claim is None:return False
        meeting_id,token=claim;workspace=self.files._path(Path('.audio_work')/token)
        workspace_owned=False
        try:
            workspace.mkdir(exist_ok=False);workspace_owned=True
            with self.db.read() as c:
                row=c.execute("SELECT * FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone()
                if row is None:raise AudioFailure('audio_decode_failed')
                source=self.files._validate_record(dict(row))
            output=workspace/'normalized.wav'
            metadata=execute_decode(source,output,self.stop,timeout=self.timeout)
            if self.stop.is_set():self._release(meeting_id,token)
            else:self._prepared(meeting_id,token,output,metadata)
        except Exception as error:
            if self.stop.is_set():self._release(meeting_id,token)
            else:self._failed(meeting_id,token,error.code if isinstance(error,AudioFailure) else 'audio_decode_failed')
            self.logger.error(json.dumps({'event':'audio_preparation_failed','meeting_id':meeting_id}))
        finally:
            # Only this freshly created attempt directory; validate again before removal.
            try:
                path=self.files._path(Path('.audio_work')/token)
                if workspace_owned and path==workspace and path.exists():
                    for child in path.iterdir():
                        if child.name=='normalized.wav':self.files._path(Path('.audio_work')/token/child.name).unlink(missing_ok=True)
                    path.rmdir()
            finally:
                with ACTIVE_LOCK:ACTIVE.discard(token)
        return True

    def start(self):
        if not self.available:return
        def loop():
            while not self.stop.is_set():
                try:worked=self.run_one()
                except Exception:
                    self.logger.error(json.dumps({'event':'audio_runner_error'}));worked=False
                if not worked:self.stop.wait(.1)
        self.thread=threading.Thread(target=loop,name='meettrace-audio',daemon=False);self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=15)
        if self.thread and self.thread.is_alive():raise RuntimeError('Audio runner did not stop.')

    def normalized(self,meeting_id):
        with self.db.read() as c:
            self.repository._meeting(c,meeting_id)
            row=c.execute('SELECT * FROM normalized_audio WHERE meeting_id=?',(meeting_id,)).fetchone()
            if row is None:return None
            metadata=PreparedAudio.model_validate_json(row['metadata_json'])
            audio=self.repository._audio(c,meeting_id)
            if audio is None or audio.duration_sec!=metadata.duration_sec or audio.original_sample_rate_hz!=metadata.original_sample_rate_hz or audio.original_channels!=metadata.original_channels or audio.format!=metadata.format:raise AudioFailure('audio_decode_failed')
            record=c.execute('SELECT * FROM files WHERE file_id=? AND meeting_id=?',(row['file_id'],meeting_id)).fetchone()
            if record is None or record['kind']!='processed':raise AudioFailure('audio_decode_failed')
            path=self.files._validate_record(dict(record))
            validate_normalized(path,metadata)
            return dict(record),metadata
