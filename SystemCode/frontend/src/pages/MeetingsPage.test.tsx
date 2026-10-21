import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { MeetingListItem, ProcessingStatus } from '../api/contracts';
import MeetingsPage, { PAGE_SIZE } from './MeetingsPage';

const V = { contract_version: '1.0.0', result_schema_version: '1.0.0' } as const;

function status(meetingId: string, patch: Partial<ProcessingStatus> = {}): ProcessingStatus {
  return { ...V, meeting_id: meetingId, stage: 'vad', status: 'queued', summary_status: 'not_started',
           transcript_revision: null, summary_revision: null, progress_percent: null, error: null, ...patch };
}

function item(n: number, patch: Partial<ProcessingStatus> = {}): MeetingListItem {
  return { ...V, meeting_id: `m${n}`, title: `Meeting ${n}`, processing: status(`m${n}`, patch) };
}

function health(ready: boolean) {
  const cap = { state: 'ready', detail: 'ok' };
  return { ...V, service: 'MeetTrace', status: 'ok', backend: 'ready', processing_ready: ready,
           capabilities: { database: cap, audio: cap, vad: cap, asr: cap, speaker: cap, summary: cap } };
}

/** Routes fetch by path: health and paginated meeting lists. */
function server(items: MeetingListItem[], ready = false) {
  const fetchMock = vi.fn(async (url: string) => {
    if (url.endsWith('/health')) return new Response(JSON.stringify(health(ready)));
    const query = new URL(url, 'http://x').searchParams;
    const offset = Number(query.get('offset'));
    const limit = Number(query.get('limit'));
    return new Response(JSON.stringify({ ...V, items: items.slice(offset, offset + limit), total: items.length, offset, limit }));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderPage() {
  return render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
}

describe('MeetingsPage', () => {
  it('lists meetings with status, stage detail and links', async () => {
    server([item(1), item(2, { status: 'partial_success', stage: 'summary' }), item(3, { status: 'failed', stage: 'audio' })]);
    renderPage();
    const list = await screen.findByRole('list');
    const rows = within(list).getAllByRole('listitem');
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByRole('link', { name: 'Meeting 1' })).toHaveAttribute('href', '/meetings/m1');
    expect(rows[0]).toHaveTextContent('Queued');
    expect(rows[0]).toHaveTextContent('Waiting for speech detection');
    expect(rows[1]).toHaveTextContent('Transcript ready; summary failed');
    expect(rows[2]).toHaveTextContent('Failed at audio preparation');
  });

  it('warns while speech processing is not connected', async () => {
    server([], false);
    renderPage();
    expect(await screen.findByRole('status')).toHaveTextContent('not connected');
    expect(await screen.findByText(/No meetings yet/)).toBeInTheDocument();
  });

  it('hides the warning when processing is ready', async () => {
    server([item(1)], true);
    renderPage();
    await screen.findByRole('list');
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('pages through the list', async () => {
    const fetchMock = server(Array.from({ length: PAGE_SIZE + 3 }, (_, k) => item(k + 1)));
    renderPage();
    expect(await screen.findByText(`1–${PAGE_SIZE} of ${PAGE_SIZE + 3}`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText(`${PAGE_SIZE + 1}–${PAGE_SIZE + 3} of ${PAGE_SIZE + 3}`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    expect(fetchMock.mock.calls.some(([url]) => url.includes(`offset=${PAGE_SIZE}`))).toBe(true);
  });

  it('shows a readable error when the server is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    renderPage();
    const alerts = await screen.findAllByRole('alert');
    expect(alerts[0]).toHaveTextContent('Cannot reach the MeetTrace server.');
  });
});
