import type {
  AcceptedResponse,
  ErrorResponse,
  HealthResponse,
  MeetingDetail,
  MeetingListResponse,
  ProcessingStatus,
  SummaryResult,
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(API_PREFIX + path, { ...init, headers: { Accept: 'application/json', ...init?.headers } });
  } catch {
    throw new ApiError('network_error', MESSAGES.network_error, null);
  }
  const headerId = response.headers.get('X-Request-ID');
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new ApiError(response.ok ? 'invalid_response' : 'internal_error',
      response.ok ? MESSAGES.invalid_response : MESSAGES.internal_error, response.status, null, headerId);
  }
  if (!response.ok) {
    if (isErrorResponse(body)) {
      throw new ApiError(body.code, body.message, response.status, body.details, body.request_id ?? headerId);
    }
    throw new ApiError('internal_error', MESSAGES.internal_error, response.status, null, headerId);
  }
  return body as T;
}

const id = (meetingId: string) => encodeURIComponent(meetingId);

export const api = {
  health: () => request<HealthResponse>('/health'),
  listMeetings: (offset = 0, limit = 20) =>
    request<MeetingListResponse>(`/meetings?offset=${offset}&limit=${limit}`),
  meeting: (meetingId: string) => request<MeetingDetail>(`/meetings/${id(meetingId)}`),
  status: (meetingId: string) => request<ProcessingStatus>(`/meetings/${id(meetingId)}/status`),
  transcript: (meetingId: string) => request<TranscriptResult>(`/meetings/${id(meetingId)}/transcript`),
  summary: (meetingId: string) => request<SummaryResult>(`/meetings/${id(meetingId)}/summary`),
  upload: (file: File, title?: string) => {
    const form = new FormData();
    form.append('file', file);
    if (title !== undefined && title.trim()) form.append('title', title.trim());
    return request<AcceptedResponse>('/meetings', { method: 'POST', body: form });
  },
};
