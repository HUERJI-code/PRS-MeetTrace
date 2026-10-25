import type { Segment, TranscriptResult } from './api/contracts';
import type { Tone } from './ui';

/** Number of speaker color slots defined in styles.css (.spk-0 … .spk-7). */
export const SPEAKER_COLORS = 8;

/** Filter key for segments whose speaker could not be attributed (speaker_id null). */
export const UNKNOWN_SPEAKER = '__unknown__';

export const speakerKey = (segment: Segment) => segment.speaker_id ?? UNKNOWN_SPEAKER;

export type TimedSegment = Segment & { start_sec: number; end_sec: number };

export const isTimed = (segment: Segment): segment is TimedSegment =>
  segment.start_sec !== null && segment.end_sec !== null;

export type SpeakerInfo = { key: string; label: string; colorClass: string; seconds: number };

/**
 * Speakers in transcript order with a stable color slot each, plus an "Unknown speaker"
 * entry when some segments are unattributed. Labels are only meaningful within one recording.
 */
export function speakerInfo(transcript: TranscriptResult): SpeakerInfo[] {
  const seconds = new Map<string, number>();
  for (const segment of transcript.segments) {
    const key = speakerKey(segment);
    const length = isTimed(segment) ? segment.end_sec - segment.start_sec : 0;
    seconds.set(key, (seconds.get(key) ?? 0) + length);
  }
  const known = transcript.speakers.map((speaker, k) => ({
    key: speaker.speaker_id,
    label: speaker.label,
    colorClass: `spk-${k % SPEAKER_COLORS}`,
    seconds: seconds.get(speaker.speaker_id) ?? 0,
  }));
  if (!seconds.has(UNKNOWN_SPEAKER)) return known;
  return [...known, { key: UNKNOWN_SPEAKER, label: 'Unknown speaker', colorClass: 'spk-unknown',
                      seconds: seconds.get(UNKNOWN_SPEAKER)! }];
}

/** IDs of timed segments covering `time`; overlapping speech can make several active at once. */
export function activeIds(segments: Segment[], time: number): Set<string> {
  const ids = new Set<string>();
  for (const segment of segments) {
    if (isTimed(segment) && segment.start_sec <= time && time < segment.end_sec) ids.add(segment.segment_id);
  }
  return ids;
}

export type Flag = { label: string; tone: Tone; title: string };

/** Markers shown next to a segment; each explains why the listener may want to check it. */
export function segmentFlags(segment: Segment): Flag[] {
  const flags: Flag[] = [];
  const speakerUnclear = segment.speaker_id === null || segment.uncertain;
  if (segment.needs_review && speakerUnclear) {
    flags.push({ label: 'Check speaker', tone: 'warning', title: 'The speaker attribution is unclear. Listen back to confirm.' });
  } else if (segment.uncertain) {
    flags.push({ label: 'Uncertain', tone: 'neutral', title: 'The speaker attribution has low confidence.' });
  }
  if (segment.overlap) {
    flags.push({ label: 'Overlap', tone: 'info', title: 'Several people speak at the same time here.' });
  }
  if (segment.alignment_status === 'failed') {
    flags.push({ label: 'No timing', tone: 'neutral', title: 'These words could not be aligned to the audio, so they cannot be played back.' });
  }
  // Review can be requested for reasons the segment fields do not name, e.g. approximate timing.
  if (segment.needs_review && flags.length === 0) {
    flags.push({ label: 'Needs review', tone: 'warning', title: 'This segment was flagged for review. Listen back to confirm the text and speaker.' });
  }
  return flags;
}

export const needsAttention = (segment: Segment) =>
  segment.needs_review || segment.alignment_status === 'failed';

/** An empty speaker selection shows everyone. */
export type TranscriptFilter = { speakers: ReadonlySet<string>; reviewOnly: boolean };

export function visibleSegments(segments: Segment[], filter: TranscriptFilter): Segment[] {
  return segments.filter((segment) =>
    (filter.speakers.size === 0 || filter.speakers.has(speakerKey(segment)))
    && (!filter.reviewOnly || needsAttention(segment)));
}
