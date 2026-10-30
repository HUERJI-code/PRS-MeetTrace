import type {
  AcceptedResponse,
  ErrorResponse,
  ExportRequest,
  ExportResult,
  HealthResponse,
  MeetingDetail,
  MeetingListResponse,
  ProcessingStatus,
  SummaryResult,
  SummaryRetryRequest,
  TranscriptResult,
} from './contracts';

export const API_PREFIX = '/api/v1';

/** Contract error codes plus two client-side conditions the backend cannot report. */
export type ErrorCode = ErrorResponse['code'] | 'network_error' | 'invalid_response';

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: ErrorCode;
  readonly details: Record<string, string> | null;
  readonly requestId: string | null;

  constructor(code: ErrorCode, message: string, status: number | null,
              details: Record<string, string> | null = null, requestId: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.details = details;
    this.requestId = requestId;
  }
}

const MESSAGES: Record<ErrorCode, string> = {
  invalid_request: 'The request was not accepted. Check the input and try again.',
  unsupported_audio: 'This file is not a supported recording (WAV, FLAC, MP3 or M4A, 1–2 channels).',
  upload_too_large: 'The file is larger than the 200 MiB upload limit.',
  duration_exceeded: 'The recording is longer than the 60-minute limit.',
  audio_decode_failed: 'The recording could not be decoded.',
  meeting_not_found: 'This meeting does not exist.',
  result_not_ready: 'This result is not ready yet.',
  version_conflict: 'The transcript changed. Reload to see the current version.',
  processing_failed: 'Processing failed for this meeting.',
  summary_failed: 'The summary could not be generated. The transcript is still available.',
  range_not_satisfiable: 'The requested part of the audio is unavailable.',
  internal_error: 'The server hit an unexpected error.',
  network_error: 'Cannot reach the MeetTrace server.',
  invalid_response: 'The server returned an unexpected response.',
};

/** User-facing text for an error code; the server message stays available on ApiError.message. */
export function describeError(code: ErrorCode): string {
  return MESSAGES[code];
}

function isErrorResponse(value: unknown): value is ErrorResponse {
  return typeof value === 'object' && value !== null
    && typeof (value as ErrorResponse).code === 'string' && (value as ErrorResponse).code in MESSAGES
    && typeof (value as ErrorResponse).message === 'string';
}

/** Shared by fetch and XHR: parse a finished response or throw the matching ApiError. */
function parse<T>(status: number, text: string, headerId: string | null): T {
  const ok = status >= 200 && status < 300;
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    throw new ApiError(ok ? 'invalid_response' : 'internal_error',
      ok ? MESSAGES.invalid_response : MESSAGES.internal_error, status, null, headerId);
  }
  if (!ok) {
    if (isErrorResponse(body)) {
      throw new ApiError(body.code, body.message, status, body.details, body.request_id ?? headerId);
    }
    throw new ApiError('internal_error', MESSAGES.internal_error, status, null, headerId);
  }
  return body as T;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  let text: string;
  try {
    response = await fetch(API_PREFIX + path, { ...init, headers: { Accept: 'application/json', ...init?.headers } });
    text = await response.text();
  } catch {
    throw new ApiError('network_error', MESSAGES.network_error, null);
  }
  return parse<T>(response.status, text, response.headers.get('X-Request-ID'));
}

/** Fraction of request bytes sent, 0..1; reported only when the browser can measure it. */
export type UploadProgress = (fraction: number) => void;

function upload(file: File, title?: string, onProgress?: UploadProgress): Promise<AcceptedResponse> {
  const form = new FormData();
  form.append('file', file);
  if (title !== undefined && title.trim()) form.append('title', title.trim());
  // XHR rather than fetch: only XHR exposes measured upload progress.
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_PREFIX}/meetings`);
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total);
    };
    xhr.onload = () => {
      try {
        resolve(parse<AcceptedResponse>(xhr.status, xhr.responseText, xhr.getResponseHeader('X-Request-ID')));
      } catch (error) {
        reject(error);
      }
    };
    xhr.onerror = () => reject(new ApiError('network_error', MESSAGES.network_error, null));
    xhr.send(form);
  });
}

const id = (meetingId: string) => encodeURIComponent(meetingId);

export const api = {
  modelStatus: () => request<ModelStartupStatus>('/model-status'),
  health: () => request<HealthResponse>('/health'),
  listMeetings: (offset = 0, limit = 20) =>
    request<MeetingListResponse>(`/meetings?offset=${offset}&limit=${limit}`),
  meeting: (meetingId: string) => request<MeetingDetail>(`/meetings/${id(meetingId)}`),
  status: (meetingId: string) => request<ProcessingStatus>(`/meetings/${id(meetingId)}/status`),
  transcript: (meetingId: string) => request<TranscriptResult>(`/meetings/${id(meetingId)}/transcript`),
  summary: (meetingId: string) => request<SummaryResult>(`/meetings/${id(meetingId)}/summary`),
  /** Regenerates only the summary; the revision guards against a transcript replaced in the meantime. */
  retrySummary: (meetingId: string, transcriptRevision: number) =>
    request<AcceptedResponse>(`/meetings/${id(meetingId)}/summary/retry`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ transcript_revision: transcriptRevision } satisfies SummaryRetryRequest),
    }),
  /** Names an immutable download for exactly these revisions; omit the summary revision for transcript only. */
  exportMeeting: (meetingId: string, { format, transcript_revision, summary_revision }: ExportRequest) => {
    const query = new URLSearchParams({ format, transcript_revision: String(transcript_revision) });
    if (summary_revision != null) query.set('summary_revision', String(summary_revision));
    return request<ExportResult>(`/meetings/${id(meetingId)}/export?${query}`);
  },
  upload,
};

export type ModelStartupStatus = { state: 'preparing' | 'downloading' | 'verifying' | 'loading' | 'ready' | 'disabled' | 'failed'; downloaded_bytes: number; total_bytes: number | null };
