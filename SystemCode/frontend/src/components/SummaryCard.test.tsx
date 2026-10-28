import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import type { AudioRecord, SummaryResult, TranscriptResult } from '../api/contracts';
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

function renderCard(patch: Partial<SummaryProps> = {}, value: SummaryResult = summary('m1'), result: TranscriptResult = transcript('m1'), record: AudioRecord | null = audio('m1')) {
  const props: SummaryProps = {
    state: 'ready', load: { state: 'ready', value }, onReload: vi.fn(), onRetry: vi.fn(() => Promise.resolve()), ...patch,
  };
  render(<TranscriptPanel load={{ state: 'ready', value: result }} record={record}
                          onRetry={vi.fn()} summary={props} />);
  return props;
}

const card = () => screen.getByRole('heading', { name: 'Summary' }).closest('section')!;
const segmentRow = (text: string) => screen.getByText(text, { selector: '.seg' });

describe('SummaryCard', () => {
  it('makes all sections text buttons without source chips', () => {
    renderCard();
    const summaryCard = within(card());
    expect(summaryCard.getByRole('heading', { name: 'Key points' })).toBeInTheDocument();
    expect(summaryCard.getByText('Owner: Speaker 2')).toBeInTheDocument();
    expect(summaryCard.queryByText(/Due:/)).toBeNull();
    for (const text of ['Budget review opened the meeting.', 'Cut the remote control cost.', 'Send revised cost estimate.']) expect(summaryCard.getByRole('button', { name: text })).toBeEnabled();
    expect(summaryCard.queryByRole('group', { name: 'Sources' })).toBeNull();
    expect(summaryCard.queryByText('No timing')).toBeNull();
    expect(summaryCard.getByText('Revision 1')).toBeInTheDocument();
  });

  it('plays and scrolls to a cited segment', async () => {
    renderCard();
    await userEvent.click(within(card()).getByRole('button', { name: 'Cut the remote control cost.' }));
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
    await userEvent.click(within(card()).getByRole('button', { name: 'Cut the remote control cost.' }));
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
    expect(scrolled).toEqual(['seg-r1-00002']);
  });

  it('plays the earliest reliable citation regardless of reference order and clears filters', async () => {
    const value = summary('m1');
    value.decisions[0]!.source_segment_ids = ['seg-r1-00004', 'missing', 'seg-r1-00003', 'seg-r1-00001', 'seg-r1-00002'];
    const refs = [...value.decisions[0]!.source_segment_ids];
    renderCard({}, value);
    await userEvent.click(screen.getByRole('button', { name: /^Speaker 2/ }));
    await userEvent.click(within(card()).getByRole('button', { name: 'Cut the remote control cost.' }));
    expect(document.querySelector('audio')!.currentTime).toBe(4);
    expect(play).toHaveBeenCalledTimes(1);
    expect(segmentRow('Let us start with the budget.')).toHaveClass('focused');
    expect(screen.getByRole('button', { name: 'All speakers' })).toHaveAttribute('aria-pressed', 'true');
    expect(value.decisions[0]!.source_segment_ids).toEqual(refs);
  });

  it.each(['[Enter]', '[Space]'])('plays summary text with keyboard %s', async (key) => {
    renderCard();
    within(card()).getByRole('button', { name: 'Send revised cost estimate.' }).focus();
    await userEvent.keyboard(key);
    expect(play).toHaveBeenCalledTimes(1);
    expect(document.querySelector('audio')!.currentTime).toBe(14);
  });

  it.each([{ ids: ['missing'] }, { ids: [] }])('disables an item without timed sources: $ids', async ({ ids }) => {
    const value = summary('m1');
    value.key_points[0]!.source_segment_ids = ids;
    renderCard({}, value);
    const target = within(card()).getByRole('button', { name: 'Budget review opened the meeting.' });
    expect(target).toBeDisabled();
    expect(target).toHaveAccessibleDescription('No timed source available.');
    await userEvent.click(target);
    expect(play).not.toHaveBeenCalled();
  });

  it('never seeks invalid or unreliable timing, using only the preceding valid anchor', async () => {
    const result = transcript('m1');
    result.segments[1]!.alignment_status = 'failed';
    result.segments[2]!.start_sec = Number.NaN;
    result.segments[3]!.end_sec = 0;
    renderCard({}, summary('m1'), result);
    for (const button of within(card()).getAllByRole('button')) {
      await userEvent.click(button);
      expect(document.querySelector('audio')!.currentTime).toBe(0.5);
    }
    expect(play).toHaveBeenCalledTimes(3);
  });

  it('disables untimed citations when no preceding reliable source exists', () => {
    const result = transcript('m1');
    result.segments.forEach((segment) => { segment.alignment_status = 'failed'; });
    renderCard({}, summary('m1'), result);
    expect(within(card()).getAllByRole('button').every((button) => button.hasAttribute('disabled'))).toBe(true);
  });

  it('disables playback when audio is unavailable', () => {
    renderCard({}, summary('m1'), transcript('m1'), null);
    expect(within(card()).getByRole('button', { name: 'Budget review opened the meeting.' })).toBeDisabled();
    expect(within(card()).getAllByText('Recording unavailable.')).toHaveLength(3);
  });

  it('disables summary playback after an audio error', () => {
    renderCard();
    fireEvent.error(document.querySelector('audio')!);
    expect(within(card()).getByRole('button', { name: 'Budget review opened the meeting.' })).toBeDisabled();
    expect(screen.getByText('The recording cannot be played.')).toBeInTheDocument();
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
