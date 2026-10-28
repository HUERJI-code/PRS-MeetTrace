import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { V, json, route } from '../test/fixtures';
import ExportCard from './ExportCard';

let clicked: string[];

beforeEach(() => {
  clicked = [];
  // jsdom does not navigate; record which links the card asked the browser to download.
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push(this.getAttribute('href') ?? '');
  });
});
afterEach(() => { vi.restoreAllMocks(); });

const result = (query: URLSearchParams) => ({
  ...V, meeting_id: 'm1', format: query.get('format'), transcript_revision: Number(query.get('transcript_revision')),
  summary_revision: query.has('summary_revision') ? Number(query.get('summary_revision')) : null,
  download_url: `/api/v1/meetings/m1/exports/readable-v1-${query.get('format')}-t${query.get('transcript_revision')}`
    + (query.has('summary_revision') ? `-s${query.get('summary_revision')}` : ''),
});

function server() {
  return route({ '/export': (url) => json(result(new URL(url, 'http://x').searchParams)) });
}

const query = (mock: ReturnType<typeof route>, k = 0) =>
  Object.fromEntries(new URL(String(mock.mock.calls[k]![0]), 'http://x').searchParams);

function renderCard(summaryRevision: number | null = 1) {
  render(<ExportCard meetingId="m1" transcriptRevision={2} summaryRevision={summaryRevision}
                     summaryNote="the summary is out of date" />);
}

describe('ExportCard', () => {
  it('downloads text with the current summary by default', async () => {
    const fetchMock = server();
    renderCard();
    expect(screen.getByRole('button', { name: 'Text' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(query(fetchMock)).toEqual({ format: 'txt', transcript_revision: '2', summary_revision: '1' });
    expect(clicked).toEqual(['/api/v1/meetings/m1/exports/readable-v1-txt-t2-s1']);
  });

  it('exports JSON with the complete current summary', async () => {
    const fetchMock = server();
    renderCard();
    await userEvent.click(screen.getByRole('button', { name: 'JSON' }));
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(query(fetchMock)).toEqual({ format: 'json', transcript_revision: '2', summary_revision: '1' });
    expect(clicked).toEqual(['/api/v1/meetings/m1/exports/readable-v1-json-t2-s1']);
  });

  it('cannot include a summary that is not current, and says why', async () => {
    const fetchMock = server();
    renderCard(null);
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.getByText(/the summary is out of date/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(query(fetchMock)).toEqual({ format: 'txt', transcript_revision: '2' });
  });

  it('explains a version conflict and does not download', async () => {
    route({ '/export': () => json({ code: 'version_conflict', message: 'x' }, { status: 409 }) });
    renderCard();
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Reload the page/);
    expect(clicked).toEqual([]);
    expect(screen.getByRole('button', { name: 'Download' })).toBeEnabled();
  });

  it('explains a server without the export routes', async () => {
    route({ '/export': () => json({ code: 'invalid_request', message: 'Not Found' }, { status: 404 }) });
    renderCard();
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Export is not available on this server yet.');
  });
});

it('does not download legacy metadata from an older running backend', async () => {
  route({ '/export': () => json({ ...V, meeting_id: 'm1', format: 'txt', transcript_revision: 2,
    summary_revision: 1, download_url: '/api/v1/meetings/m1/exports/txt-t2-s1' }) });
  renderCard();
  await userEvent.click(screen.getByRole('button', { name: 'Download' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Restart the backend');
  expect(clicked).toEqual([]);
});
