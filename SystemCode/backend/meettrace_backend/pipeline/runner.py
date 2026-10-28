"""Explicit synchronous, cooperative pipeline. No model implementations or daemon."""
import hashlib
import json
import threading
import time
from pydantic import TypeAdapter
from meettrace_contracts import (SpeechIntervals, WordTimeline, SpeakerTimeline,
    TranscriptResult, SummaryResult, Revision, unique, validate_summary)
from ..persistence.database import Conflict
from ..persistence.repository import identifier
from ..summary.service import safe_failure_reason
from .contracts import Recording, Recognition, Context, Cancelled, Versions
from .store import Store


class SummaryTimedOut(RuntimeError):
    """An independent summary budget expired after transcription was saved."""


class Pipeline:
    def __init__(self, repository, audio_runner, services, *, timeout=120.0, stop=None, max_timeout=120.0):
        if type(max_timeout) not in (int, float) or not 0 < max_timeout <= 21600:
            raise ValueError('Pipeline maximum deadline must be within 21600 seconds.')
        if type(timeout) not in (int, float) or not 0 < timeout <= max_timeout:
            raise ValueError('Pipeline deadline exceeds the configured bound.')
        self.repo = repository
        self.audio = audio_runner
        self.services = services
        self.versions = Versions.model_validate_json(services.versions.model_dump_json())
        self.store = Store(repository)
        self.timeout = timeout
        self.stop = stop if stop is not None else threading.Event()

    def _event(self, job, stage, outcome):
        # Only generated job ID and fixed enum values; no inputs, model text,
        # versions, exception body or paths enter diagnostic events.
        self.audio.logger.info(json.dumps({'event': 'pipeline_stage', 'job_id': job['job_id'],
                                          'stage': stage, 'outcome': outcome}))

    def _input(self, meeting_id):
        identifier(meeting_id)
        audio = self.repo.get_meeting(meeting_id)['audio']
        if audio is None:
            raise Conflict('Prepared audio is required.')
        if audio.is_demo != self.services.demo:
            raise Conflict('Demo adapters may only process explicitly marked demo recordings.')
        if self.services.demo:
            with self.repo.db.read() as c:
                if not c.execute('SELECT 1 FROM demo_provenance WHERE meeting_id=?', (meeting_id,)).fetchone():
                    raise Conflict('Demo provenance is required.')
        normalized = self.audio.normalized(meeting_id)
        if normalized is None:
            raise Conflict('Validated normalized audio is required.')
        record, metadata = normalized
        recording = Recording(meeting_id=meeting_id, duration_sec=audio.duration_sec,
            normalized_path=self.audio.files._path(record['relative_path']),
            normalized_sha256=record['sha256'], normalized_samples=metadata.normalized_samples)
        fingerprint = hashlib.sha256(json.dumps({'meeting_id': meeting_id, 'sha256': record['sha256'],
            'metadata': metadata.model_dump(mode='json'), 'demo': audio.is_demo}, sort_keys=True).encode()).hexdigest()
        return recording, fingerprint

    def _validate(self, result, model, recording, stage, revision=None):
        if not isinstance(result, model):
            raise ValueError('Adapter returned the wrong contract.')
        result = model.model_validate_json(result.model_dump_json(warnings=False))
        if result.meeting_id != recording.meeting_id or (hasattr(result, 'duration_sec') and result.duration_sec != recording.duration_sec):
            raise ValueError('Adapter recording or duration differs.')
        expected = self.versions.asr if stage == 'alignment' else getattr(self.versions, stage)
        if result.model_version != expected:
            raise ValueError('Adapter model version differs from declared configuration.')
        if stage == 'alignment' and result.alignment_version != self.versions.alignment:
            raise ValueError('Alignment version differs.')
        if revision is not None and result.transcript_revision != revision:
            raise ValueError('Adapter transcript revision differs.')
        if isinstance(result, Recognition):
            unique([word.word_id for word in result.words])
        return result

    @staticmethod
    def _copy(value):
        return type(value).model_validate_json(value.model_dump_json())

    def run(self, meeting_id, *, request_key='initial'):
        recording, fingerprint = self._input(meeting_id)
        job, token = self.store.claim(meeting_id, request_key, 'full', fingerprint, self.versions.model_dump_json())
        if token is None:
            return self.repo.get_status(meeting_id)
        context = Context(self.stop, time.monotonic() + self.timeout)
        target = job['target_revision']
        try:
            def stage(name, model, call, verify=None):
                context.check()
                self.store.stage(job, token, name)
                self._event(job, name, 'started')
                result = self.store.load(job, name, model)
                fresh = result is None
                if fresh:
                    result = call()
                context.check()
                result = self._validate(result, model, recording, name,
                    target if name in ('alignment', 'transcript') else None)
                if verify is not None:
                    verify(result)
                if fresh:
                    self.store.checkpoint(job, token, name, result)
                self._event(job, name, 'completed' if fresh else 'resumed')
                return result

            vad = stage('vad', SpeechIntervals, lambda: self.services.vad(self._copy(recording), context))
            common = dict(meeting_id=meeting_id, duration_sec=recording.duration_sec)
            silent = not vad.intervals
            def empty(result):
                if silent and any(getattr(result, field, []) for field in ('words', 'speakers', 'intervals', 'segments')):
                    raise ValueError('No-speech processing must remain empty.')
            def aligned(result):
                empty(result)
                if [(w.word_id, w.text) for w in result.words] != [(w.word_id, w.text) for w in recognition.words]:
                    raise ValueError('Alignment changed recognized words.')
            def merged(result):
                empty(result)
                self._validate_merge(words, speakers, result)
            recognition = stage('asr', Recognition, lambda: Recognition(**common, model_version=self.versions.asr, words=[]) if silent else
                self.services.asr(self._copy(recording), self._copy(vad), context), empty)
            words = stage('alignment', WordTimeline, lambda: WordTimeline(**common, model_version=self.versions.asr,
                alignment_version=self.versions.alignment, transcript_revision=target, words=[]) if silent else
                self.services.alignment(self._copy(recording), self._copy(vad), self._copy(recognition), target, context), aligned)
            speakers = stage('speaker', SpeakerTimeline, lambda: SpeakerTimeline(**common, model_version=self.versions.speaker,
                speakers=[], intervals=[]) if silent else self.services.speaker(self._copy(recording), self._copy(vad), context), empty)
            transcript = stage('transcript', TranscriptResult, lambda: TranscriptResult(**common, model_version=self.versions.transcript,
                transcript_revision=target, speakers=[], segments=[]) if silent else
                self.services.transcript(self._copy(recording), self._copy(words), self._copy(speakers), target, context), merged)
            context.check()
            self.store.publish_transcript(job, token, vad, words, speakers, transcript)
            self.store.stage(job, token, 'summary')
            self._event(job, 'summary', 'started')
            if self.services.summary is None:
                self.store.finish_failure(job, token, code='summary_not_configured')
                return self.repo.get_status(meeting_id)
            revision = self.store.next_summary(job, token)
            summary = SummaryResult(meeting_id=meeting_id, transcript_revision=target, summary_revision=revision,
                model_version=self.versions.summary, key_points=[], decisions=[], action_items=[]) if silent else self.services.summary(self._copy(transcript), revision, context)
            summary = self._summary(summary, transcript, recording, revision)
            context.check()
            self.store.publish_summary(job, token, summary)
            self._event(job, 'summary', 'completed')
        except SummaryTimedOut:
            self.store.finish_failure(job, token, code='processing_timeout')
            self._event(job, 'summary', 'failed')
        except Cancelled:
            self.store.finish_failure(job, token, cancelled=True)
            self._event(job, 'done', 'cancelled')
        except Conflict:
            # A later revision or new owner fences this attempt. Never touch it.
            try:
                self.store.finish_failure(job, token)
            except Conflict:
                pass
            raise Conflict('Processing ownership or result revision changed.') from None
        except Exception as exc:
            try:
                self.store.finish_failure(job, token, code=safe_failure_reason(exc))
            except Conflict:
                raise Conflict('Processing ownership or result revision changed.') from None
            self._event(job, 'done', 'failed')
        finally:
            self.store.abandon(job, token)
            self.store.release_local(token)
        return self.repo.get_status(meeting_id)

    @staticmethod
    def _validate_merge(words, speakers, transcript):
        if transcript.speakers != speakers.speakers:
            raise ValueError('Merge changed recording speaker identities.')
        if ' '.join(s.text for s in transcript.segments).split() != ' '.join(w.text for w in words.words).split():
            raise ValueError('Merge changed recognized text.')
        # Preserve word coverage and timing per segment. A failed word only makes
        # its containing segment untimed; other reliably aligned segments survive.
        cursor = 0
        for segment in transcript.segments:
            tokens = segment.text.split()
            covered = []
            consumed = []
            while len(consumed) < len(tokens) and cursor < len(words.words):
                word = words.words[cursor]
                covered.append(word); consumed.extend(word.text.split()); cursor += 1
            if consumed != tokens or not covered:
                raise ValueError('Merge split or changed recognized word coverage.')
            if segment.alignment_status == 'aligned':
                if any(w.alignment_status == 'failed' for w in covered) or segment.start_sec != covered[0].start_sec or segment.end_sec != covered[-1].end_sec:
                    raise ValueError('Merge invented timing or concealed failed alignment.')
        if cursor != len(words.words):
            raise ValueError('Merge omitted recognized words.')

    def _summary(self, summary, transcript, recording, revision):
        summary = self._validate(summary, SummaryResult, recording, 'summary', transcript.transcript_revision)
        if summary.summary_revision != revision:
            raise ValueError('Summary target revision differs.')
        validate_summary(transcript, summary)
        if not transcript.segments and (summary.key_points or summary.decisions or summary.action_items):
            raise ValueError('Empty transcript requires an empty summary.')
        return summary

    def retry_summary(self, meeting_id, transcript_revision, *, request_key):
        claimed = self.claim_summary(meeting_id, transcript_revision, request_key=request_key)
        return self.repo.get_status(meeting_id) if claimed is None else self.finish_summary(*claimed)

    def claim_summary(self, meeting_id, transcript_revision, *, request_key):
        """Validate and own a summary-only retry; None when this key already completed.

        Separate from finish_summary so the HTTP route can report conflicts
        synchronously and run the summary service in the background.
        """
        TypeAdapter(Revision).validate_python(transcript_revision, strict=True)
        recording, fingerprint = self._input(meeting_id)
        # Retry is bound to the selected transcript, not to ASR/VAD implementations.
        versions = json.dumps({'summary': self.versions.summary}, sort_keys=True)
        job, token = self.store.claim(meeting_id, request_key, 'summary', fingerprint, versions, transcript_revision)
        return None if token is None else (job, token, recording)

    def finish_summary(self, job, token, recording):
        meeting_id = job['meeting_id']
        transcript_revision = job['expected_transcript']
        context = Context(self.stop, time.monotonic() + self.timeout)
        try:
            context.check()
            self._event(job, 'summary', 'started')
            transcript = self.repo.get_result(meeting_id, 'transcript', transcript_revision)
            revision = job['target_revision']
            summary = SummaryResult(meeting_id=meeting_id, transcript_revision=transcript_revision, summary_revision=revision,
                model_version=self.versions.summary, key_points=[], decisions=[], action_items=[]) if not transcript.segments else self.services.summary(self._copy(transcript), revision, context)
            summary = self._summary(summary, transcript, recording, revision)
            context.check()
            self.store.publish_summary(job, token, summary)
            self._event(job, 'summary', 'completed')
        except SummaryTimedOut:
            self.store.finish_failure(job, token, code='processing_timeout')
            self._event(job, 'summary', 'failed')
        except Cancelled:
            self.store.finish_failure(job, token, cancelled=True)
            self._event(job, 'summary', 'cancelled')
        except Conflict:
            try:
                self.store.finish_failure(job, token)
            except Conflict:
                pass
            raise Conflict('Processing ownership or result revision changed.') from None
        except Exception as exc:
            try:
                self.store.finish_failure(job, token, code=safe_failure_reason(exc))
            except Conflict:
                raise Conflict('Processing ownership or result revision changed.') from None
            self._event(job, 'summary', 'failed')
        finally:
            self.store.abandon(job, token)
            self.store.release_local(token)
        return self.repo.get_status(meeting_id)
