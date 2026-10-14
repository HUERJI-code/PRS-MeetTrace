"""Validated internal records; byte content never enters SQLite."""
from datetime import datetime, timezone
import json
import re
import sqlite3
from uuid import uuid4
from pydantic import TypeAdapter
from meettrace_contracts import (ID, AudioRecord, ProcessingStatus, TranscriptResult, SummaryResult, SpeechIntervals, WordTimeline, SpeakerTimeline, MeetingDetail, validate_summary)
from .database import Conflict, Missing, Corrupt

KINDS = {'transcript':TranscriptResult, 'summary':SummaryResult, 'vad':SpeechIntervals, 'words':WordTimeline, 'speaker':SpeakerTimeline}

def identifier(value):
    value = TypeAdapter(ID).validate_python(value, strict=True)
    if value.lower() in {'con','prn','aux','nul',*[f'com{i}' for i in range(1,10)],*[f'lpt{i}' for i in range(1,10)]}:
        raise ValueError('Reserved filesystem identifier.')
    return value

class Repository:
    def __init__(self, database):
        self.db = database

    def _meeting(self, c, meeting_id):
        identifier(meeting_id)
        row = c.execute('SELECT * FROM meetings WHERE meeting_id=?', (meeting_id,)).fetchone()
        if row is None:
            raise Missing('Meeting does not exist.')
        if row['meeting_id'] != meeting_id:
            raise Missing('Meeting identifier case differs.')
        return row

    def _result(self, c, meeting_id, kind, revision=None):
        self._meeting(c, meeting_id)
        if kind not in KINDS:
            raise ValueError('Unknown result kind.')
        current_requested = revision is None
        if revision is None:
            pointer = c.execute('SELECT revision FROM current_results WHERE meeting_id=? AND kind=?',(meeting_id,kind)).fetchone()
            if pointer is None:
                return None
            revision = pointer[0]
        if type(revision) is not int or revision < 1:
            raise ValueError('Invalid revision.')
        row = c.execute('SELECT payload_json FROM results WHERE meeting_id=? AND kind=? AND revision=?',(meeting_id,kind,revision)).fetchone()
        if row is None:
            raise Missing('Result does not exist.')
        try:
            obj = KINDS[kind].model_validate_json(row[0])
            self._check_audio(c, meeting_id, obj)
            if kind == 'transcript' and obj.transcript_revision != revision:
                raise ValueError('Transcript revision differs.')
            if kind == 'words' and obj.transcript_revision != revision:
                raise ValueError('Word revision differs.')
            if kind == 'summary':
                if obj.summary_revision != revision:
                    raise ValueError('Summary revision differs.')
                transcript = self._result(c, meeting_id, 'transcript', obj.transcript_revision)
                validate_summary(transcript, obj)
                if current_requested and obj.transcript_revision != self._current(c,meeting_id,'transcript'):
                    raise ValueError('Current summary references an old transcript.')
            return obj
        except (ValueError, Missing):
            raise Corrupt('Stored result failed contract validation.') from None

    def _check_audio(self, c, meeting_id, obj):
        row = self._meeting(c, meeting_id)
        if obj.meeting_id != meeting_id:
            raise ValueError('Object belongs to another meeting.')
        if row['audio_json'] is None:
            raise Conflict('Decoded audio is not available.')
        audio = self._audio(c, meeting_id)
        if audio.meeting_id != meeting_id or hasattr(obj,'duration_sec') and audio.duration_sec != obj.duration_sec:
            raise ValueError('Result recording or duration differs.')

    def _insert_meeting(self,c,title,original_filename,meeting_id):
        if not isinstance(title,str) or not title.strip() or len(title)>200 or not isinstance(original_filename,str) or not original_filename.strip() or len(original_filename)>255:
            raise ValueError('Invalid meeting metadata.')
        meeting_id=identifier(meeting_id)
        status=ProcessingStatus(meeting_id=meeting_id,stage='upload',status='queued',summary_status='not_started',transcript_revision=None,summary_revision=None)
        c.execute('INSERT INTO meetings VALUES(?,?,?,?,?,NULL)',(meeting_id,title,original_filename,datetime.now(timezone.utc).isoformat(),status.model_dump_json()))
        return status

    def create_meeting(self, title, original_filename, meeting_id=None):
        meeting_id=identifier(meeting_id if meeting_id is not None else 'mt_'+uuid4().hex)
        try:
            with self.db.transaction() as c:
                self._insert_meeting(c,title,original_filename,meeting_id)
        except sqlite3.IntegrityError:
            raise Conflict('Meeting already exists.') from None
        return meeting_id

    def get_meeting(self, meeting_id):
        with self.db.read() as c:
            row=dict(self._meeting(c,meeting_id))
            row['processing']=self._status(c,meeting_id)
            row['audio']=self._audio(c,meeting_id)
            del row['status_json'];del row['audio_json']
            return row

    def list_meetings(self, offset=0, limit=20):
        from meettrace_contracts import ListRequest
        query=ListRequest(offset=offset,limit=limit)
        with self.db.read() as c:
            total=c.execute('SELECT count(*) FROM meetings').fetchone()[0]
            rows=c.execute('SELECT meeting_id,title,original_filename,created_at FROM meetings ORDER BY created_at DESC, meeting_id COLLATE BINARY ASC LIMIT ? OFFSET ?',(query.limit,query.offset)).fetchall()
            return {'items':[dict(r) for r in rows],'total':total,'offset':offset,'limit':limit}

    def _audio(self,c,meeting_id):
        row=self._meeting(c,meeting_id)
        if row['audio_json'] is None:
            return None
        try:
            audio=AudioRecord.model_validate_json(row['audio_json'])
            original=c.execute("SELECT byte_size FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone()
            if audio.audio_url!=f'/api/v1/meetings/{meeting_id}/audio' or audio.meeting_id!=meeting_id or audio.title!=row['title'] or audio.original_filename!=row['original_filename'] or original is None or original[0]!=audio.upload_bytes:
                raise ValueError('Audio metadata differs from meeting/file.')
            return audio
        except ValueError:
            raise Corrupt('Stored audio failed contract validation.') from None

    def save_audio(self,audio):
        audio=AudioRecord.model_validate_json(audio.model_dump_json())
        with self.db.transaction() as c:
            row=self._meeting(c,audio.meeting_id)
            if row['audio_json'] is not None:
                raise Conflict('Decoded audio is immutable.')
            original=c.execute("SELECT byte_size FROM files WHERE meeting_id=? AND kind='original'",(audio.meeting_id,)).fetchone()
            if audio.audio_url!=f'/api/v1/meetings/{audio.meeting_id}/audio' or original is None or original[0]!=audio.upload_bytes or row['title']!=audio.title or row['original_filename']!=audio.original_filename:
                raise ValueError('Audio metadata differs from original meeting/file.')
            c.execute('UPDATE meetings SET audio_json=? WHERE meeting_id=?',(audio.model_dump_json(),audio.meeting_id))

    def _status(self,c,meeting_id):
        row=self._meeting(c,meeting_id)
        try:
            status=ProcessingStatus.model_validate_json(row['status_json'])
            transcript=self._result(c,meeting_id,'transcript')
            summary=self._result(c,meeting_id,'summary')
            if status.meeting_id!=meeting_id or status.transcript_revision!=(None if transcript is None else transcript.transcript_revision) or status.summary_revision!=(None if summary is None else summary.summary_revision):
                raise ValueError('Stored status pointers differ.')
            if (summary is not None)!=(status.summary_status=='completed'):
                raise ValueError('Stored summary availability differs.')
            if row['audio_json'] is not None:
                MeetingDetail(audio=self._audio(c,meeting_id),processing=status,transcript=transcript,summary=summary)
            return status
        except ValueError:
            raise Corrupt('Stored processing status failed validation.') from None

    def get_status(self,meeting_id):
        with self.db.read() as c:
            return self._status(c,meeting_id)

    def _current(self,c,meeting_id,kind):
        row=c.execute('SELECT revision FROM current_results WHERE meeting_id=? AND kind=?',(meeting_id,kind)).fetchone()
        return None if row is None else row[0]

    def _cas(self,c,meeting_id,expected_transcript,expected_summary):
        for value in (expected_transcript,expected_summary):
            if value is not None and (type(value) is not int or value<1):
                raise ValueError('Expected revisions must be positive integers or null.')
        if self._current(c,meeting_id,'transcript')!=expected_transcript or self._current(c,meeting_id,'summary')!=expected_summary:
            raise Conflict('Current result revision changed.')

    def _save_status(self,c,status):
        status=ProcessingStatus.model_validate_json(status.model_dump_json())
        c.execute('UPDATE meetings SET status_json=? WHERE meeting_id=?',(status.model_dump_json(),status.meeting_id))
        self._status(c,status.meeting_id)

    def save_status(self,status,*,expected_transcript,expected_summary):
        status=ProcessingStatus.model_validate_json(status.model_dump_json())
        with self.db.transaction() as c:
            self._meeting(c,status.meeting_id)
            self._cas(c,status.meeting_id,expected_transcript,expected_summary)
            self._save_status(c,status)

    def get_result(self,meeting_id,kind,revision=None):
        with self.db.read() as c:
            return self._result(c,meeting_id,kind,revision)

    def save_result(self,kind,result,*,expected_transcript,expected_summary):
        if kind not in KINDS or not isinstance(result,KINDS[kind]):
            raise ValueError('Wrong result kind or model.')
        result=KINDS[kind].model_validate_json(result.model_dump_json())
        with self.db.transaction() as c:
            self._check_audio(c,result.meeting_id,result)
            self._cas(c,result.meeting_id,expected_transcript,expected_summary)
            status=self._status(c,result.meeting_id).model_dump()
            previous=c.execute('SELECT max(revision) FROM results WHERE meeting_id=? AND kind=?',(result.meeting_id,kind)).fetchone()[0] or 0
            revision=previous+1
            if kind=='transcript':
                if result.transcript_revision!=revision:
                    raise Conflict('Transcript revision must increment by one.')
                c.execute("DELETE FROM current_results WHERE meeting_id=? AND kind='summary'",(result.meeting_id,))
                status.update(stage='summary',status='processing',transcript_revision=revision,summary_revision=None,
                              summary_status='stale' if previous else 'not_started',error=None,progress_percent=None)
            elif kind=='summary':
                transcript=self._result(c,result.meeting_id,'transcript')
                if transcript is None or result.summary_revision!=revision:
                    raise Conflict('Summary revision must increment and requires current transcript.')
                validate_summary(transcript,result)
                status.update(stage='done',status='completed',summary_status='completed',summary_revision=revision,error=None,progress_percent=None)
            elif kind=='words' and result.transcript_revision!=revision:
                raise Conflict('Word timeline revision must increment by one.')
            c.execute('INSERT INTO results VALUES(?,?,?,?)',(result.meeting_id,kind,revision,result.model_dump_json()))
            c.execute('INSERT INTO current_results VALUES(?,?,?) ON CONFLICT(meeting_id,kind) DO UPDATE SET revision=excluded.revision',(result.meeting_id,kind,revision))
            self._save_status(c,ProcessingStatus.model_validate(status))
            return revision

    def http_detail(self,meeting_id):
        with self.db.read() as c:
            row=self._meeting(c,meeting_id)
            audio=self._audio(c,meeting_id)
            if audio is None:
                return None
            return MeetingDetail(audio=audio,processing=self._status(c,meeting_id),
                                 transcript=self._result(c,meeting_id,'transcript'),summary=self._result(c,meeting_id,'summary'))

    def http_list(self,offset=0,limit=20):
        from meettrace_contracts import ListRequest,MeetingListResponse,MeetingListItem
        query=ListRequest(offset=offset,limit=limit)
        with self.db.read() as c:
            total=c.execute('SELECT count(*) FROM meetings').fetchone()[0]
            rows=c.execute("""SELECT m.*, p_t.revision AS t_rev, p_s.revision AS s_rev,
                        t.payload_json AS t_json, s.payload_json AS s_json, f.byte_size AS original_size
                        FROM meetings m
                        LEFT JOIN current_results p_t ON p_t.meeting_id=m.meeting_id AND p_t.kind='transcript'
                        LEFT JOIN current_results p_s ON p_s.meeting_id=m.meeting_id AND p_s.kind='summary'
                        LEFT JOIN results t ON t.meeting_id=p_t.meeting_id AND t.kind='transcript' AND t.revision=p_t.revision
                        LEFT JOIN results s ON s.meeting_id=p_s.meeting_id AND s.kind='summary' AND s.revision=p_s.revision
                        LEFT JOIN files f ON f.meeting_id=m.meeting_id AND f.kind='original'
                        ORDER BY m.created_at DESC,m.meeting_id COLLATE BINARY ASC LIMIT ? OFFSET ?""",(query.limit,query.offset)).fetchall()
            items=[]
            for row in rows:
                try:
                    status=ProcessingStatus.model_validate_json(row['status_json'])
                    if status.meeting_id!=row['meeting_id'] or status.transcript_revision!=row['t_rev'] or status.summary_revision!=row['s_rev'] or (status.summary_status=='completed')!=(row['s_rev'] is not None):
                        raise ValueError('List status/pointers differ.')
                    if row['audio_json'] is None:
                        if row['t_rev'] is not None or row['s_rev'] is not None:raise ValueError('Results require audio.')
                    else:
                        audio=AudioRecord.model_validate_json(row['audio_json'])
                        if audio.title!=row['title'] or audio.original_filename!=row['original_filename'] or audio.upload_bytes!=row['original_size'] or audio.audio_url!=f"/api/v1/meetings/{row['meeting_id']}/audio":
                            raise ValueError('Audio metadata differs.')
                        transcript=TranscriptResult.model_validate_json(row['t_json']) if row['t_json'] is not None else None
                        summary=SummaryResult.model_validate_json(row['s_json']) if row['s_json'] is not None else None
                        if (transcript is None)!=(row['t_rev'] is None) or (summary is None)!=(row['s_rev'] is None):raise ValueError('Result pointers are missing.')
                        MeetingDetail(audio=audio,processing=status,transcript=transcript,summary=summary)
                    items.append(MeetingListItem(meeting_id=row['meeting_id'],title=row['title'],processing=status))
                except ValueError:
                    raise Corrupt('Stored list records failed validation.') from None
            return MeetingListResponse(items=items,total=total,offset=query.offset,limit=query.limit)

    def http_result(self,meeting_id,kind):
        with self.db.read() as c:
            return self._status(c,meeting_id),self._result(c,meeting_id,kind)
