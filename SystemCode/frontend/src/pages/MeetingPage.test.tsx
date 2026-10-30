import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProcessingStatus } from '../api/contracts';
import { V, audio, health, json, route, status, summary, transcript } from '../test/fixtures';
import { POLL_DELAYS_MS } from '../status';
import MeetingPage from './MeetingPage';

function renderPage(id = 'm1') {
  return render(
    <MemoryRouter initialEntries={[`/meetings/${id}`]}>
      <Routes><Route path="/meetings/:meetingId" element={<MeetingPage />} /></Routes>
    </MemoryRouter>,
  );
}

/** Serves the given statuses in order (the last one repeats). */
function server(statuses: ProcessingStatus[], { ready = true, detail = true } = {}) {
  let k = 0;
  return route({
    '/health': () => json(health(ready)),
    '/model-status': () => json({ state: ready ? 'ready' : 'disabled', downloaded_bytes: 0, total_bytes: null }),
    '/status': () => json(statuses[Math.min(k++, statuses.length - 1)]),
    '/transcript': () => json(transcript('m1')),
    '/summary': () => json(summary('m1')),
    '/export': () => json({ ...V, meeting_id: 'm1', format: 'txt', transcript_revision: 3,
      summary_revision: null, download_url: '/api/v1/meetings/m1/exports/readable-v1-txt-t3' }),
    '/meetings/m1': () => (detail
      ? json({ ...V, audio: audio('m1'), processing: statuses[0], transcript: null, summary: null })
      : json({ code: 'result_not_ready', message: 'not ready' }, { status: 409 })),
  });
}

const statusCalls = (mock: ReturnType<typeof route>) =>
  mock.mock.calls.filter(([url]) => String(url).endsWith('/status')).length;

describe('MeetingPage', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
  afterEach(() => { vi.useRealTimers(); });

  it('polls while active and stops once completed', async () => {
    const fetchMock = server([
      status('m1', { stage: 'audio', status: 'processing' }),
      status('m1', { stage: 'asr', status: 'processing' }),
      status('m1', { stage: 'done', status: 'completed', summary_status: 'completed', transcript_revision: 1, summary_revision: 1 }),
    ]);
    renderPage();
    expect(await screen.findByText('Processing', { selector: '.badge' })).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(POLL_DELAYS_MS[0]!));
    await act(() => vi.advanceTimersByTimeAsync(POLL_DELAYS_MS[0]!));
    expect(await screen.findByText('Completed', { selector: '.badge' })).toBeInTheDocument();
    expect(await screen.findByText('Good morning, everyone.')).toBeInTheDocument();
    const calls = statusCalls(fetchMock);
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(statusCalls(fetchMock)).toBe(calls);
  });

  it('shows the recording details and title once audio is prepared', async () => {
    server([status('m1', { stage: 'asr', status: 'processing' })]);
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Weekly sync' })).toBeInTheDocument();
    expect(screen.getByText('12:34')).toBeInTheDocument();
    expect(screen.getByText('48 kHz · stereo')).toBeInTheDocument();
  });

  it('labels demo recordings', async () => {
    route({
      '/health': () => json(health(true)),
      '/status': () => json(status('m1', { stage: 'done', status: 'completed', transcript_revision: 1, summary_revision: 1 })),
      '/meetings/m1': () => json({ ...V, audio: audio('m1', { is_demo: true }), processing: status('m1'), transcript: null, summary: null }),
    });
    renderPage();
    expect(await screen.findByText('Demo data')).toBeInTheDocument();
  });

  it('marks the failed stage and explains the error', async () => {
    server([status('m1', { stage: 'audio', status: 'failed', error: { ...V, code: 'audio_decode_failed', message: 'x', details: null, request_id: null } })]);
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('The recording could not be decoded.');
    expect(screen.getByText('Audio preparation').closest('li')).toHaveClass('failed');
    expect(screen.getByText('Upload').closest('li')).toHaveClass('done');
  });

  it('keeps the transcript visible on partial success', async () => {
    server([status('m1', { stage: 'summary', status: 'partial_success', summary_status: 'failed', transcript_revision: 2 })]);
    renderPage();
    expect(await screen.findByText(/summary could not be generated/)).toBeInTheDocument();
    expect(await screen.findByText('Good morning, everyone.')).toBeInTheDocument();
  });

  it('moves processing beside the transcript and fetches it once per revision', async () => {
    const fetchMock = server([status('m1', { stage: 'done', status: 'completed', summary_status: 'completed',
                                             transcript_revision: 1, summary_revision: 1 })]);
    renderPage();
    expect(await screen.findByRole('slider', { name: 'Seek' })).toBeInTheDocument();
    expect(await screen.findByText('Good morning, everyone.')).toBeInTheDocument();
    expect(document.querySelector('audio')).toHaveAttribute('src', '/api/v1/meetings/m1/audio');
    expect(screen.getByRole('heading', { name: 'Processing' })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/transcript'))).toHaveLength(1);
  });

  it('shows the completed summary with text playback', async () => {
    const fetchMock = server([status('m1', { stage: 'done', status: 'completed', summary_status: 'completed',
                                             transcript_revision: 1, summary_revision: 1 })]);
    renderPage();
    expect(await screen.findByText('Cut the remote control cost.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cut the remote control cost.' })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/summary'))).toHaveLength(1);
  });

  it('does not request a summary that is not completed', async () => {
    const fetchMock = server([status('m1', { stage: 'summary', status: 'partial_success', summary_status: 'failed',
                                             transcript_revision: 1 })]);
    renderPage();
    expect(await screen.findByRole('button', { name: 'Retry summary' })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/summary'))).toBe(false);
  });

  it('retries a failed summary for the current revision and resumes polling', async () => {
    let polls = 0;
    let retried = false;
    const failed = status('m1', { stage: 'summary', status: 'partial_success', summary_status: 'failed', transcript_revision: 1 });
    const queued = status('m1', { stage: 'summary', status: 'queued', summary_status: 'queued', transcript_revision: 1 });
    const done = status('m1', { stage: 'done', status: 'completed', summary_status: 'completed',
                                transcript_revision: 1, summary_revision: 1 });
    const fetchMock = route({
      '/health': () => json(health(true)),
      // After the retry the server reports queued once, then completed.
      '/status': () => json(!retried ? failed : polls++ === 0 ? queued : done),
      '/transcript': () => json(transcript('m1')),
      '/summary': () => json(summary('m1')),
      '/summary/retry': () => {
        retried = true;
        return json({ ...V, meeting_id: 'm1', status: queued, status_url: '/api/v1/meetings/m1/status' }, { status: 202 });
      },
      '/meetings/m1': () => json({ ...V, audio: audio('m1'), processing: failed, transcript: null, summary: null }),
    });
    renderPage();
    (await screen.findByRole('button', { name: 'Retry summary' })).click();
    expect(await screen.findByText('Summary not ready yet')).toBeInTheDocument();
    const [, init] = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/summary/retry'))!;
    expect(init).toMatchObject({ method: 'POST', body: JSON.stringify({ transcript_revision: 1 }) });
    await act(() => vi.advanceTimersByTimeAsync(POLL_DELAYS_MS[0]!));
    expect(await screen.findByText('Cut the remote control cost.')).toBeInTheDocument();
  });

  it('offers export of the revisions on screen', async () => {
    const fetchMock = server([status('m1', { stage: 'summary', status: 'partial_success', summary_status: 'failed', transcript_revision: 3 })]);
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Export' })).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /Include summary/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Transcript only.*could not be generated/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Download' }));
    await vi.waitFor(() => expect(download).toHaveBeenCalledOnce());
    const [url] = fetchMock.mock.calls.find(([value]) => String(value).includes('/export?'))!;
    expect(Object.fromEntries(new URL(String(url), 'http://x').searchParams)).toEqual({
      format: 'txt', transcript_revision: '3',
    });
  });

  it('jumps to the export card from the header', async () => {
    server([status('m1', { stage: 'done', status: 'completed', summary_status: 'completed', transcript_revision: 1, summary_revision: 1 })]);
    renderPage();
    const exportCard = (await screen.findByRole('heading', { name: 'Export' })).closest('#export')!;
    const scroll = vi.fn();
    exportCard.scrollIntoView = scroll;
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    expect(scroll).toHaveBeenCalledWith({ block: 'start' });
  });

  it('has no export before a transcript exists', async () => {
    server([status('m1', { stage: 'asr', status: 'processing' })]);
    renderPage();
    await screen.findByRole('heading', { name: 'Weekly sync' });
    expect(screen.queryByRole('heading', { name: 'Export' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Export' })).toBeNull();
  });

  it('retries a transcript request that failed', async () => {
    let k = 0;
    route({
      '/health': () => json(health(true)),
      '/status': () => json(status('m1', { stage: 'done', status: 'completed', transcript_revision: 1, summary_revision: 1 })),
      '/transcript': () => (k++ === 0
        ? json({ code: 'internal_error', message: 'boom' }, { status: 500 })
        : json(transcript('m1'))),
      '/meetings/m1': () => json({ ...V, audio: audio('m1'), processing: status('m1'), transcript: null, summary: null }),
    });
    renderPage();
    expect(await screen.findByText('The server hit an unexpected error.')).toBeInTheDocument();
    screen.getByRole('button', { name: 'Try again' }).click();
    expect(await screen.findByText('Good morning, everyone.')).toBeInTheDocument();
  });

  it('explains a queue that waits for unconnected models', async () => {
    server([status('m1', { stage: 'vad', status: 'queued' })], { ready: false });
    renderPage();
    expect(await screen.findByText(/Speech processing is not connected/)).toBeInTheDocument();
    expect(screen.getByText('Speech detection').closest('li')).toHaveClass('current');
  });

  it('backs off and keeps retrying after a transient error', async () => {
    let k = 0;
    const fetchMock = route({
      '/health': () => json(health(true)),
      '/status': () => {
        k += 1;
        if (k === 2) throw new TypeError('offline');
        return json(status('m1', { stage: 'audio', status: 'processing' }));
      },
    });
    renderPage();
    await screen.findByText('Processing', { selector: '.badge' });
    await act(() => vi.advanceTimersByTimeAsync(POLL_DELAYS_MS[0]!));
    expect(await screen.findByText(/Retrying automatically/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(POLL_DELAYS_MS[1]!));
    expect(statusCalls(fetchMock)).toBe(3);
    expect(screen.queryByText(/Retrying automatically/)).toBeNull();
  });

  it('shows not found and stops polling for unknown meetings', async () => {
    const fetchMock = route({
      '/health': () => json(health(true)),
      '/status': () => json({ code: 'meeting_not_found', message: 'no' }, { status: 404 }),
    });
    renderPage();
    expect(await screen.findByText('Meeting not found')).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(statusCalls(fetchMock)).toBe(1);
  });
});
