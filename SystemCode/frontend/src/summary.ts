import { describeError, type ApiError } from './api/client';
import type { ProcessingStatus } from './api/contracts';

/** Versions from the explicit demo pipeline start with "mock-" and must be labeled as such. */
export const isMockVersion = (version: string) => version.startsWith('mock-');

export type SummaryState = 'none' | 'waiting' | 'running' | 'ready' | 'failed' | 'stale';

/** What the summary card shows; nothing before a transcript exists, since summaries cite its segments. */
export function summaryState(processing: ProcessingStatus): SummaryState {
  if (processing.transcript_revision === null) return 'none';
  switch (processing.summary_status) {
    case 'completed': return processing.summary_revision === null ? 'waiting' : 'ready';
    case 'failed': return 'failed';
    case 'stale': return 'stale';
    case 'processing': return 'running';
    default: return 'waiting';
  }
}

/**
 * A server with no summary service answers 409 result_not_ready to a retry of an existing transcript;
 * an older server without the route answers with the base 404.
 */
export function retryErrorMessage(error: ApiError): string {
  if (error.status === 409 && error.code === 'result_not_ready') return 'Summary generation is not connected on this server yet.';
  if (error.status === 404 && error.code === 'invalid_request') return 'Summary retry is not available on this server yet.';
  return describeError(error.code);
}

/** Why the summary cannot be included in an export right now. */
export function summaryUnavailableNote(state: SummaryState): string {
  switch (state) {
    case 'failed': return 'the summary could not be generated';
    case 'stale': return 'the summary is out of date';
    default: return 'the summary is not ready yet';
  }
}
