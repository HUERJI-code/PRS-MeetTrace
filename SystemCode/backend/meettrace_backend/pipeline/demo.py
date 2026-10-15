"""Recognizable synthetic adapters, available only through explicit opt-in."""
import io
import math
import struct
import wave
from meettrace_contracts import (SpeechIntervals, WordTimeline, SpeakerTimeline,
    TranscriptResult, SummaryResult)
from .contracts import Services, Versions, Recognition


def synthetic_wav(*, silence=False):
    output = io.BytesIO()
    with wave.open(output, 'wb') as file:
        file.setnchannels(1); file.setsampwidth(2); file.setframerate(16000)
        file.writeframes(b''.join(struct.pack('<h', 0 if silence else int(1000 * math.sin(2 * math.pi * 440 * n / 16000))) for n in range(32000)))
    return output.getvalue()


def mock_services(scenario='success'):
    if scenario not in ('success', 'silence', 'processing-failure', 'summary-failure'):
        raise ValueError('Unknown demo scenario.')
    versions = Versions(**{name: 'mock-' + name + '-v1' for name in Versions.model_fields})

    def vad(recording, context):
        context.check()
        return SpeechIntervals(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=versions.vad, intervals=[] if scenario == 'silence' else
            [{'start_sec': 0.25 * recording.duration_sec, 'end_sec': 0.75 * recording.duration_sec}])

    def asr(recording, speech, context):
        context.check()
        if scenario == 'processing-failure':
            raise RuntimeError('Deliberate mock processing failure.')
        return Recognition(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=versions.asr, words=[{'word_id': 'demo_word_1', 'text': '[MOCK]'},
                {'word_id': 'demo_word_2', 'text': 'Synthetic'}, {'word_id': 'demo_word_3', 'text': 'demonstration.'}])

    def alignment(recording, speech, recognition, revision, context):
        context.check()
        start = speech.intervals[0].start_sec
        step = (speech.intervals[0].end_sec - start) / len(recognition.words)
        return WordTimeline(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=versions.asr, alignment_version=versions.alignment, transcript_revision=revision,
            words=[dict(word.model_dump(), start_sec=start + i * step, end_sec=start + (i + 1) * step,
                alignment_status='aligned') for i, word in enumerate(recognition.words)])

    def speaker(recording, speech, context):
        context.check()
        return SpeakerTimeline(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=versions.speaker, speakers=[{'speaker_id': 'demo_speaker_1', 'label': 'Speaker 1'}],
            intervals=[dict(interval.model_dump(), speaker_id='demo_speaker_1') for interval in speech.intervals])

    def transcript(recording, words, speakers, revision, context):
        context.check()
        return TranscriptResult(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
            model_version=versions.transcript, transcript_revision=revision, speakers=speakers.speakers,
            segments=[{'segment_id': 'demo_segment_1', 'text': ' '.join(w.text for w in words.words),
                'speaker_id': 'demo_speaker_1', 'start_sec': words.words[0].start_sec,
                'end_sec': words.words[-1].end_sec, 'alignment_status': 'aligned'}])

    def summary(transcript, revision, context):
        context.check()
        if scenario == 'summary-failure':
            raise RuntimeError('Deliberate mock summary failure.')
        return SummaryResult(meeting_id=transcript.meeting_id, transcript_revision=transcript.transcript_revision,
            summary_revision=revision, model_version=versions.summary, key_points=[{'item_id': 'demo_point_1',
                'text': '[MOCK] Synthetic demonstration; no meeting content was recognized.',
                'source_segment_ids': [transcript.segments[0].segment_id]}], decisions=[], action_items=[])

    return Services(versions, vad, asr, alignment, speaker, transcript, summary, demo=True)
