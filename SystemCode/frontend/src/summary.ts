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

/** The retry route is planned in the contract; a server without it answers with the base 404. */
export function retryErrorMessage(error: ApiError): string {
  if (error.status === 404 && error.code === 'invalid_request') return 'Summary retry is not available on this server yet.';
  return describeError(error.code);
}
