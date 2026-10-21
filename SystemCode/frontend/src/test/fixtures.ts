import { vi } from 'vitest';
import type { AudioRecord, HealthResponse, MeetingListItem, ProcessingStatus } from '../api/contracts';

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
