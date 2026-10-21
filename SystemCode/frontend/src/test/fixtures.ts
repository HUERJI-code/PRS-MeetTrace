import { vi } from 'vitest';
import type {
  AudioRecord, HealthResponse, MeetingListItem, ProcessingStatus, Segment, SummaryResult, TranscriptResult,
} from '../api/contracts';

export const V = { contract_version: '1.0.0', result_schema_version: '1.0.0' } as const;

export function status(meetingId: string, patch: Partial<ProcessingStatus> = {}): ProcessingStatus {
  return { ...V, meeting_id: meetingId, stage: 'vad', status: 'queued', summary_status: 'not_started',
           transcript_revision: null, summary_revision: null, progress_percent: null, error: null, ...patch };
}

export function item(n: number, patch: Partial<ProcessingStatus> = {}): MeetingListItem {
  return { ...V, meeting_id: `m${n}`, title: `Meeting ${n}`, processing: status(`m${n}`, patch) };
}

/** Health 1.1.0 freezes processing_ready=false; `true` models a future contract once models are connected. */
export function health(ready: boolean): Omit<HealthResponse, 'processing_ready'> & { processing_ready: boolean } {
  const cap = { state: 'ready' as const, detail: 'ok' };
  return { contract_version: '1.1.0', result_schema_version: '1.1.0', service: 'MeetTrace', status: 'ok',
           backend: 'ready', processing_ready: ready,
           capabilities: { database: cap, audio: cap, vad: cap, asr: cap, speaker: cap, summary: cap } };
}

export function audio(meetingId: string, patch: Partial<AudioRecord> = {}): AudioRecord {
  return { ...V, meeting_id: meetingId, title: 'Weekly sync', original_filename: 'sync.wav', format: 'wav',
           upload_bytes: 2_097_152, duration_sec: 754.2, original_sample_rate_hz: 48000, original_channels: 2,
           sample_rate_hz: 16000, channels: 1, audio_url: `/api/v1/meetings/${meetingId}/audio`, is_demo: false, ...patch };
}

export function segment(id: string, start: number | null, end: number | null, text: string,
                        patch: Partial<Segment> = {}): Segment {
  return { segment_id: id, speaker_id: 'spk-1', text, start_sec: start, end_sec: end,
           alignment_status: start === null ? 'failed' : 'aligned', overlap: false, uncertain: false,
           needs_review: false, ...patch };
}

/** Two speakers, one overlap, one review flag and one unaligned segment. */
export function transcript(meetingId: string, patch: Partial<TranscriptResult> = {}): TranscriptResult {
  return {
    ...V, meeting_id: meetingId, duration_sec: 754.2, model_version: 'merge-overlap-v1', transcript_revision: 1,
    language: 'en',
    speakers: [{ speaker_id: 'spk-1', label: 'Speaker 1' }, { speaker_id: 'spk-2', label: 'Speaker 2' }],
    segments: [
      segment('seg-r1-00000', 0.5, 4, 'Good morning, everyone.'),
      segment('seg-r1-00001', 4, 9, 'Let us start with the budget.'),
      segment('seg-r1-00002', 9.5, 15, 'I think we can cut the remote cost.', { speaker_id: 'spk-2', overlap: true }),
      segment('seg-r1-00003', 14, 18, 'Agreed.', { speaker_id: null, uncertain: true, needs_review: true }),
      segment('seg-r1-00004', null, null, 'um so'),
    ],
    ...patch,
  };
}

/** Cites the fixture transcript: one timed source per item, plus the unaligned segment. */
export function summary(meetingId: string, patch: Partial<SummaryResult> = {}): SummaryResult {
  return {
    ...V, meeting_id: meetingId, transcript_revision: 1, summary_revision: 1, model_version: 'summary-v1',
    status: 'completed',
    key_points: [{ item_id: 'kp-1', text: 'Budget review opened the meeting.', source_segment_ids: ['seg-r1-00001'] }],
    decisions: [{ item_id: 'd-1', text: 'Cut the remote control cost.',
                  source_segment_ids: ['seg-r1-00002', 'seg-r1-00004'] }],
    action_items: [{ item_id: 'a-1', text: 'Send revised cost estimate.', source_segment_ids: ['seg-r1-00003'],
                     owner: 'Speaker 2', due_date: null }],
    ...patch,
  };
}

export const json = (body: unknown, init?: ResponseInit) => new Response(JSON.stringify(body), init);

/** fetch stub routing by path suffix; unmatched paths fail the test loudly. */
export function route(handlers: Record<string, (url: string) => Response | Promise<Response>>) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    const path = new URL(url, 'http://x').pathname;
    const key = Object.keys(handlers).find((k) => path.endsWith(k));
    if (!key) throw new Error(`Unexpected request ${url}`);
    return handlers[key]!(url);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}
