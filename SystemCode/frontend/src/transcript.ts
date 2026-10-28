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

/** Reliable source intervals only; approximate playback never changes source data. */
export const isReliable = (segment: Segment): segment is TimedSegment =>
  isTimed(segment) && segment.alignment_status === 'aligned'
  && Number.isFinite(segment.start_sec) && Number.isFinite(segment.end_sec)
  && segment.start_sec >= 0 && segment.end_sec > segment.start_sec;

/** Build before filtering: untimed passages share the preceding reliable playback anchor. */
export function playbackTargets(segments: Segment[]): Map<string, TimedSegment> {
  const targets = new Map<string, TimedSegment>();
  let previous: TimedSegment | undefined;
  for (const segment of segments) {
    if (isReliable(segment)) previous = segment;
    if (previous) targets.set(segment.segment_id, previous);
  }
  return targets;
}

export type SpeakerInfo = { key: string; label: string; colorClass: string; seconds: number };

/**
 * Speakers in transcript order with a stable color slot each, plus an "Unknown speaker"
 * entry when some segments are unattributed. Labels are only meaningful within one recording.
 */
export function speakerInfo(transcript: TranscriptResult): SpeakerInfo[] {
  const seconds = new Map<string, number>();
  for (const segment of transcript.segments) {
    const key = speakerKey(segment);
    const length = isReliable(segment) ? segment.end_sec - segment.start_sec : 0;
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
  if (!isReliable(segment)) {
    flags.push({ label: 'No timing', tone: 'neutral', title: 'These words have no reliable timing.' });
  }
  // Review can be requested for reasons the segment fields do not name, e.g. approximate timing.
  if (segment.needs_review && flags.length === 0) {
    flags.push({ label: 'Needs review', tone: 'warning', title: 'This segment was flagged for review. Listen back to confirm the text and speaker.' });
  }
  return flags;
}

export const needsAttention = (segment: Segment) =>
  segment.needs_review || !isReliable(segment);

/** An empty speaker selection shows everyone. */
export type TranscriptFilter = { speakers: ReadonlySet<string>; reviewOnly: boolean };

export function visibleSegments(segments: Segment[], filter: TranscriptFilter): Segment[] {
  return segments.filter((segment) =>
    (filter.speakers.size === 0 || filter.speakers.has(speakerKey(segment)))
    && (!filter.reviewOnly || needsAttention(segment)));
}

/** Consecutive segments of one speaker; reading paragraphs are a separate display concern. */
export type Turn = { key: string; segments: Segment[] };

/** A display slice retains its complete source segment, including its original timing. */
export type ReadingSlice = { segment: Segment; text: string };

const READING_LIMIT = 240;
const ABBREVIATION = /(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|vs|etc|e\.g|i\.e)|\b[A-Z]|(?:\b[A-Za-z]\.)+[A-Za-z])\.$/i;

function endsSentence(text: string): boolean {
  const end = text.trimEnd().replace(/["'”’)}\]]+$/, '');
  return /[!?]$/.test(end) || (end.endsWith('.') && !ABBREVIATION.test(end));
}

/**
 * Readable short passages, not inferred linguistic sentences or new alignment units. Existing
 * punctuation takes precedence; unpunctuated speech is bounded by length and available timing.
 * Splitting within a source segment never estimates a sub-slice playback time.
 */
export function readingParagraphs(segments: Segment[]): ReadingSlice[][] {
  // Whitespace stays attached to its source token, so concatenating slices recovers exact text.
  const atoms = segments.flatMap((segment) =>
    (segment.text.match(/\S+\s*|\s+/g) ?? ['']).map((text) => ({ segment, text })));
  const paragraphs: ReadingSlice[][] = [];
  const opening = /^(?:So|But|And|The|Um|Uh|We|We'll|I'd|It|This|That|Now|However)$/;
  const dangling = /\b(?:a|an|the|and|or|but|because|of|to|for|with|in|on|at|from|by|if|as|that|our|their|some|other|um|uh|er|ah)$/i;
  let begin = 0;
  while (begin < atoms.length) {
    let length = 0;
    let natural = -1;
    let safe = -1;
    let firstTime: number | null = null;
    let end = begin;
    for (; end < atoms.length; end += 1) {
      const atom = atoms[end]!;
      const prior = atoms[end - 1];
      const sourceStart = end === begin || prior?.segment !== atom.segment;
      const timed = isTimed(atom.segment);
      const previousWord = prior?.text.trim() ?? '';
      const word = atom.text.trim();
      if (end > begin) {
        if (endsSentence(previousWord)) break;
        // Only explicit discourse starters, never arbitrary capitals such as I, iPod or L.E.D.
        if (length >= 80 && opening.test(word) && !dangling.test(previousWord)) natural = end;
        if (length >= 160 && !dangling.test(previousWord)) safe = end;
        const pause = sourceStart && prior && prior.segment !== atom.segment
          && isTimed(prior.segment) && isTimed(atom.segment) && atom.segment.start_sec - prior.segment.end_sec >= 1.5;
        const duration = sourceStart && isTimed(atom.segment) && firstTime !== null && atom.segment.end_sec - firstTime >= 18;
        if (length >= 60 && (pause || duration)) {
          // A timed boundary can fall inside an unfinished phrase; prefer an earlier natural opening.
          end = natural > begin ? natural : !dangling.test(previousWord) ? end : safe > begin ? safe : end;
          break;
        }
        if (length + atom.text.length > READING_LIMIT) {
          end = natural > begin ? natural : safe > begin ? safe : end;
          break;
        }
      }
      if (timed && firstTime === null) firstTime = atom.segment.start_sec;
      length += atom.text.length + (sourceStart && end > begin ? 1 : 0);
    }
    const paragraph: ReadingSlice[] = [];
    for (const atom of atoms.slice(begin, end)) {
      const last = paragraph[paragraph.length - 1];
      if (last?.segment === atom.segment) last.text += atom.text;
      else paragraph.push({ ...atom });
    }
    paragraphs.push(paragraph);
    begin = end;
  }
  return paragraphs;
}

/**
 * Groups visible segments into speaker turns. Segments join a turn only when they are also adjacent
 * in the full transcript, so a filter never glues together speech from different parts of the meeting.
 */
export function groupTurns(visible: Segment[], order: ReadonlyMap<string, number>): Turn[] {
  const turns: Turn[] = [];
  let previous = -2;
  for (const segment of visible) {
    const index = order.get(segment.segment_id) ?? -2;
    const last = turns[turns.length - 1];
    if (last && last.key === speakerKey(segment) && index === previous + 1) last.segments.push(segment);
    else turns.push({ key: speakerKey(segment), segments: [segment] });
    previous = index;
  }
  return turns;
}

/** Flags that hold for every segment of a turn; these go in the turn header instead of on the words. */
export function sharedFlags(segments: Segment[]): Flag[] {
  const lists = segments.map(segmentFlags);
  return (lists[0] ?? []).filter((flag) => lists.every((list) => list.some((other) => other.label === flag.label)));
}

const MARK_PRIORITY: Tone[] = ['warning', 'info', 'neutral'];

/** Underline tone for words carrying the given flags; the most urgent flag wins. */
export function markTone(flags: Flag[]): Tone | null {
  return MARK_PRIORITY.find((tone) => flags.some((flag) => flag.tone === tone)) ?? null;
}
