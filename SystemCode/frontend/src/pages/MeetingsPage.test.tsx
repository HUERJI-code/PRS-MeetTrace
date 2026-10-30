import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { MeetingListItem } from '../api/contracts';
import { V, health, item, json, route } from '../test/fixtures';
import MeetingsPage, { PAGE_SIZE } from './MeetingsPage';

function server(items: MeetingListItem[], ready = false) {
  return route({
    '/health': () => json(health(ready)),
    '/model-status': () => json({ state: ready ? 'ready' : 'disabled', downloaded_bytes: 0, total_bytes: null }),
    '/meetings': (url) => {
      const query = new URL(url, 'http://x').searchParams;
      const offset = Number(query.get('offset'));
      const limit = Number(query.get('limit'));
      return json({ ...V, items: items.slice(offset, offset + limit), total: items.length, offset, limit });
    },
  });
}

function renderPage() {
  return render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
}

describe('MeetingsPage', () => {
  it('lists meetings with status, stage detail and links', async () => {
    server([item(1), item(2, { status: 'partial_success', stage: 'summary' }), item(3, { status: 'failed', stage: 'audio' })]);
    renderPage();
    const list = await screen.findByRole('list', { name: 'Meetings' });
    const rows = within(list).getAllByRole('link');
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveAttribute('href', '/meetings/m1');
    expect(rows[0]).toHaveTextContent('Meeting 1');
    expect(rows[0]).toHaveTextContent('Queued');
    expect(rows[0]).toHaveTextContent('Waiting for speech detection');
    expect(rows[1]).toHaveTextContent('Transcript ready; summary failed');
    expect(rows[2]).toHaveTextContent('Failed at audio preparation');
  });

  it('warns while speech processing is not connected', async () => {
    server([], false);
    renderPage();
    expect(await screen.findByText(/Speech processing is not connected/)).toBeInTheDocument();
    expect(await screen.findByText('No meetings yet')).toBeInTheDocument();
  });

  it('hides the warning when processing is ready', async () => {
    server([item(1)], true);
    renderPage();
    await screen.findByRole('list', { name: 'Meetings' });
    expect(screen.queryByText(/Speech processing is not connected/)).toBeNull();
  });

  it('pages through the list', async () => {
    const fetchMock = server(Array.from({ length: PAGE_SIZE + 3 }, (_, k) => item(k + 1)));
    renderPage();
    expect(await screen.findByText(`1–${PAGE_SIZE} of ${PAGE_SIZE + 3}`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText(`${PAGE_SIZE + 1}–${PAGE_SIZE + 3} of ${PAGE_SIZE + 3}`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes(`offset=${PAGE_SIZE}`))).toBe(true);
  });

  it('shows a readable error when the server is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    renderPage();
    const alerts = await screen.findAllByRole('alert');
    expect(alerts[0]).toHaveTextContent('Cannot reach the MeetTrace server.');
  });
});
