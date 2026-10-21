import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import type { TranscriptResult } from '../api/contracts';
import { audio, transcript } from '../test/fixtures';
import TranscriptPanel from './TranscriptPanel';

let play: ReturnType<typeof vi.fn>;

beforeEach(() => {
  // jsdom has no media playback; emulate the events a browser would fire.
  play = vi.fn(function (this: HTMLMediaElement) {
    this.dispatchEvent(new Event('play'));
    return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(play as unknown as () => Promise<void>);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (this: HTMLMediaElement) {
    this.dispatchEvent(new Event('pause'));
  });
});
afterEach(() => { vi.restoreAllMocks(); });

function renderPanel(value: TranscriptResult = transcript('m1'), onRetry = vi.fn()) {
  render(<TranscriptPanel load={{ state: 'ready', value }} record={audio('m1')} onRetry={onRetry} />);
  return onRetry;
}

const rows = () => screen.getAllByRole('listitem');
const row = (text: string) => screen.getByText(text).closest('li')!;

describe('TranscriptPanel', () => {
  it('renders speakers, continuation rows and review markers', () => {
    renderPanel();
    expect(rows()).toHaveLength(5);
    expect(within(row('Good morning, everyone.')).getByText('Speaker 1')).toBeVisible();
    expect(row('Let us start with the budget.')).toHaveClass('continued');
    expect(within(row('I think we can cut the remote cost.')).getByText('Overlap')).toBeInTheDocument();
    expect(within(row('Agreed.')).getByText('Check speaker')).toBeInTheDocument();
    expect(within(row('Agreed.')).getByText('Unknown speaker')).toBeInTheDocument();
    expect(within(row('um so')).getByRole('button', { name: 'No timing available' })).toBeDisabled();
    expect(screen.getByText(/Revision 1/)).toHaveTextContent('merge-overlap-v1');
  });

  it('plays from a segment and highlights it', async () => {
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: 'Play from 0:09' }));
    expect(play).toHaveBeenCalledTimes(1);
    expect(document.querySelector('audio')!.currentTime).toBe(9.5);
    expect(row('I think we can cut the remote cost.')).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
  });

  it('follows the audio position reported by the player', () => {
    renderPanel();
    const element = document.querySelector('audio')!;
    fireEvent.play(element);
    element.currentTime = 14.5;
    fireEvent.timeUpdate(element);
    expect(row('I think we can cut the remote cost.')).toHaveAttribute('aria-current', 'true');
    expect(row('Agreed.')).toHaveAttribute('aria-current', 'true');
    expect(row('Good morning, everyone.')).not.toHaveAttribute('aria-current');
  });

  it('ignores clicks on segments without timing', async () => {
    renderPanel();
    await userEvent.click(screen.getByText('um so'));
    expect(play).not.toHaveBeenCalled();
  });

  it('filters by speaker and by review need', async () => {
    renderPanel();
    const filters = screen.getByRole('group', { name: 'Filter by speaker' });
    await userEvent.click(within(filters).getByRole('button', { name: /Speaker 2/ }));
    expect(rows().map((li) => li.textContent)).toEqual([expect.stringContaining('remote cost')]);
    await userEvent.click(within(filters).getByRole('button', { name: /Unknown speaker/ }));
    expect(rows()).toHaveLength(2);
    await userEvent.click(within(filters).getByRole('button', { name: 'All speakers' }));
    expect(rows()).toHaveLength(5);

    await userEvent.click(screen.getByRole('button', { name: /Needs review/ }));
    expect(rows().map((li) => li.querySelector('p')!.textContent)).toEqual(['Agreed.', 'um so']);
    await userEvent.click(within(filters).getByRole('button', { name: /Speaker 2/ }));
    expect(screen.getByText('No segments match these filters')).toBeInTheDocument();
  });

  it('seeks with the keyboard on the timeline', () => {
    renderPanel();
    const slider = screen.getByRole('slider', { name: 'Seek' });
    fireEvent.keyDown(slider, { key: 'ArrowRight' });
    fireEvent.keyDown(slider, { key: 'ArrowRight' });
    expect(slider).toHaveAttribute('aria-valuenow', '10');
    fireEvent.keyDown(slider, { key: 'End' });
    expect(slider).toHaveAttribute('aria-valuetext', '12:34 of 12:34');
    fireEvent.keyDown(slider, { key: 'Home' });
    expect(slider).toHaveAttribute('aria-valuenow', '0');
    expect(play).not.toHaveBeenCalled();
  });

  it('dims timeline spans of filtered-out speakers', async () => {
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: /Speaker 2/ }));
    const spans = [...document.querySelectorAll('.timeline .span')];
    expect(spans).toHaveLength(4);
    expect(spans.map((span) => span.classList.contains('dim'))).toEqual([true, true, false, true]);
  });

  it('reports a recording that cannot be played', () => {
    renderPanel();
    fireEvent.error(document.querySelector('audio')!);
    expect(screen.getByText('The recording cannot be played.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Play' })).toBeDisabled();
  });

  it('explains an empty transcript', () => {
    renderPanel(transcript('m1', { speakers: [], segments: [] }));
    expect(screen.getByText('No speech detected')).toBeInTheDocument();
  });

  it('offers a retry when loading fails', async () => {
    const onRetry = vi.fn();
    render(<TranscriptPanel load={{ state: 'error', error: new ApiError('network_error', 'x', null) }}
                            record={null} onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Cannot reach the MeetTrace server.');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
