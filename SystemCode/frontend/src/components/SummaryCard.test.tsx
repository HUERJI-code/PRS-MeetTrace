import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import type { SummaryResult } from '../api/contracts';
import { audio, summary, transcript } from '../test/fixtures';
import type { SummaryProps } from './SummaryCard';
import TranscriptPanel from './TranscriptPanel';

let play: ReturnType<typeof vi.fn>;
let scrolled: string[];

beforeEach(() => {
  play = vi.fn(() => Promise.resolve());
  scrolled = [];
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(play as unknown as () => Promise<void>);
  // jsdom lacks scrollIntoView; record which rows were brought into view.
  Element.prototype.scrollIntoView = function (this: HTMLElement) {
    scrolled.push(this.dataset.segmentId ?? '');
  };
});
afterEach(() => {
  vi.restoreAllMocks();
  delete (Element.prototype as Partial<Element>).scrollIntoView;
});

function renderCard(patch: Partial<SummaryProps> = {}, value: SummaryResult = summary('m1')) {
  const props: SummaryProps = {
    state: 'ready', load: { state: 'ready', value }, onReload: vi.fn(), onRetry: vi.fn(() => Promise.resolve()), ...patch,
  };
  render(<TranscriptPanel load={{ state: 'ready', value: transcript('m1') }} record={audio('m1')}
                          onRetry={vi.fn()} summary={props} />);
  return props;
}

const card = () => screen.getByRole('heading', { name: 'Summary' }).closest('section')!;
const segmentRow = (text: string) => screen.getByText(text, { selector: '.seg' });

describe('SummaryCard', () => {
  it('lists sections with owners and source times', () => {
    renderCard();
    const summaryCard = within(card());
    expect(summaryCard.getByRole('heading', { name: 'Key points' })).toBeInTheDocument();
    expect(summaryCard.getByText('Owner: Speaker 2')).toBeInTheDocument();
    expect(summaryCard.queryByText(/Due:/)).toBeNull();
    expect(summaryCard.getByRole('button', { name: 'Play source at 0:04, Speaker 1' })).toBeInTheDocument();
    expect(summaryCard.getByRole('button', { name: 'Show source, Speaker 1, no timing' })).toBeInTheDocument();
    expect(summaryCard.getByText('Revision 1')).toBeInTheDocument();
  });

  it('plays and scrolls to a cited segment', async () => {
    renderCard();
    await userEvent.click(within(card()).getByRole('button', { name: /source at 0:09/ }));
    expect(play).toHaveBeenCalledTimes(1);
    expect(document.querySelector('audio')!.currentTime).toBe(9.5);
    expect(segmentRow('I think we can cut the remote cost.')).toHaveClass('focused');
    expect(scrolled).toEqual(['seg-r1-00002']);
  });

  it('does not let playback following override the scroll to a cited segment', async () => {
    play.mockImplementation(function (this: HTMLMediaElement) {
      this.dispatchEvent(new Event('play'));
      return Promise.resolve();
    });
    renderCard();
    await userEvent.click(within(card()).getByRole('button', { name: /source at 0:09/ }));
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
    expect(scrolled).toEqual(['seg-r1-00002']);
  });

  it('shows an untimed source without playing and clears filters that hide it', async () => {
    renderCard();
    await userEvent.click(screen.getByRole('button', { name: /^Speaker 2/ }));
    expect(screen.queryByText('um so', { selector: '.seg' })).toBeNull();
    await userEvent.click(within(card()).getByRole('button', { name: /no timing/ }));
    expect(segmentRow('um so')).toHaveClass('focused');
    expect(play).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'All speakers' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('labels mock summaries', () => {
    renderCard({}, summary('m1', { model_version: 'mock-summary-v1' }));
    expect(within(card()).getByText('Mock summary')).toBeInTheDocument();
  });

  it('explains an empty summary', () => {
    renderCard({}, summary('m1', { key_points: [], decisions: [], action_items: [] }));
    expect(screen.getByText('Nothing to summarize')).toBeInTheDocument();
  });

  it('retries a failed summary and reports a server without the retry route', async () => {
    const onRetry = vi.fn()
      .mockRejectedValueOnce(new ApiError('invalid_request', 'Not Found', 404))
      .mockResolvedValueOnce(undefined);
    renderCard({ state: 'failed', load: null, onRetry });
    expect(within(card()).getByText(/could not be generated/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry summary' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Summary retry is not available on this server yet.');
    await userEvent.click(screen.getByRole('button', { name: 'Retry summary' }));
    expect(onRetry).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('offers regeneration when the summary belongs to another transcript revision', () => {
    renderCard({}, summary('m1', { transcript_revision: 0 }));
    expect(screen.getByText(/transcript changed after this summary/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Regenerate summary' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Key points' })).toBeNull();
  });

  it('shows progress while the summary is generated', () => {
    renderCard({ state: 'running', load: null });
    expect(screen.getByText('Writing the summary')).toBeInTheDocument();
  });

  it('reloads a summary request that failed', async () => {
    const props = renderCard({ load: { state: 'error', error: new ApiError('internal_error', 'x', 500) } });
    await userEvent.click(within(card()).getByRole('button', { name: 'Try again' }));
    expect(props.onReload).toHaveBeenCalledTimes(1);
  });
});
