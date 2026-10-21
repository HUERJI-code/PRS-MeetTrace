import { describe, expect, it } from 'vitest';
import { ApiError } from './api/client';
import type { ProcessingStatus } from './api/contracts';
import { isMockVersion, retryErrorMessage, summaryState, summaryUnavailableNote } from './summary';
import { status } from './test/fixtures';

describe('summaryState', () => {
  it('shows nothing before a transcript exists', () => {
    expect(summaryState(status('m1', { summary_status: 'failed' }))).toBe('none');
  });

  it('maps summary statuses once a transcript exists', () => {
    const at = (summary_status: ProcessingStatus['summary_status'], summary_revision: number | null = null) =>
      summaryState(status('m1', { transcript_revision: 1, summary_status, summary_revision }));
    expect(at('not_started')).toBe('waiting');
    expect(at('queued')).toBe('waiting');
    expect(at('processing')).toBe('running');
    expect(at('completed', 2)).toBe('ready');
    expect(at('failed')).toBe('failed');
    expect(at('stale')).toBe('stale');
  });
});

describe('retryErrorMessage', () => {
  it('explains a server without the retry route', () => {
    expect(retryErrorMessage(new ApiError('invalid_request', 'Not Found', 404))).toMatch(/not available on this server/);
  });

  it('explains a server without a summary service', () => {
    expect(retryErrorMessage(new ApiError('result_not_ready', 'x', 409))).toMatch(/not connected on this server/);
  });

  it('uses the contract message otherwise', () => {
    expect(retryErrorMessage(new ApiError('version_conflict', 'x', 409))).toMatch(/transcript changed/);
  });
});

it('explains why a summary cannot be exported', () => {
  expect(summaryUnavailableNote('failed')).toMatch(/could not be generated/);
  expect(summaryUnavailableNote('stale')).toMatch(/out of date/);
  expect(summaryUnavailableNote('running')).toMatch(/not ready/);
});

it('recognizes mock versions', () => {
  expect(isMockVersion('mock-summary-v1')).toBe(true);
  expect(isMockVersion('summary-v1')).toBe(false);
});
