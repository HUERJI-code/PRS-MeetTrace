import { describe, expect, it } from 'vitest';
import { segment, transcript } from './test/fixtures';
import {
  UNKNOWN_SPEAKER, playbackTargets, activeIds, groupTurns, markTone, readingParagraphs, segmentFlags, sharedFlags, speakerInfo, visibleSegments,
} from './transcript';

describe('speakerInfo', () => {
  it('keeps transcript order, assigns color slots and appends unknown speakers', () => {
    const info = speakerInfo(transcript('m1'));
    expect(info.map((s) => [s.label, s.colorClass])).toEqual([
      ['Speaker 1', 'spk-0'], ['Speaker 2', 'spk-1'], ['Unknown speaker', 'spk-unknown'],
    ]);
    expect(info[0]!.seconds).toBeCloseTo(8.5);
  });

  it('omits the unknown entry when every segment is attributed', () => {
    const t = transcript('m1', { segments: [segment('a', 0, 1, 'hi')] });
    expect(speakerInfo(t).map((s) => s.key)).toEqual(['spk-1', 'spk-2']);
  });

  it('cycles colors after eight speakers', () => {
    const speakers = Array.from({ length: 9 }, (_, k) => ({ speaker_id: `s${k}`, label: `S${k}` }));
    expect(speakerInfo(transcript('m1', { speakers, segments: [] }))[8]!.colorClass).toBe('spk-0');
  });
});

describe('activeIds', () => {
  const segments = transcript('m1').segments;
  it('uses half-open intervals', () => {
    expect([...activeIds(segments, 4)]).toEqual(['seg-r1-00001']);
    expect([...activeIds(segments, 9.2)]).toEqual([]);
  });
  it('returns every segment of an overlap', () => {
    expect([...activeIds(segments, 14.5)]).toEqual(['seg-r1-00002', 'seg-r1-00003']);
  });
});

describe('segmentFlags', () => {
  it('prefers needs_review over uncertain and marks overlap and missing timing', () => {
    const [, , overlap, review, untimed] = transcript('m1').segments;
    expect(segmentFlags(overlap!).map((f) => f.label)).toEqual(['Overlap']);
    expect(segmentFlags(review!).map((f) => f.label)).toEqual(['Check speaker']);
    expect(segmentFlags(untimed!).map((f) => f.label)).toEqual(['No timing']);
    expect(segmentFlags(segment('x', 0, 1, 'x', { uncertain: true })).map((f) => f.label)).toEqual(['Uncertain']);
  });

  it('names the review reason instead of always blaming the speaker', () => {
    const labels = (patch: Parameters<typeof segment>[4]) => segmentFlags(segment('x', 0, 1, 'x', patch)).map((f) => f.label);
    expect(labels({ needs_review: true, uncertain: true })).toEqual(['Check speaker']);
    expect(labels({ needs_review: true, overlap: true })).toEqual(['Overlap']);
    expect(segmentFlags(segment('x', null, null, 'x', { needs_review: true })).map((f) => f.label)).toEqual(['No timing']);
    expect(labels({ needs_review: true })).toEqual(['Needs review']);
  });
});

describe('visibleSegments', () => {
  const segments = transcript('m1').segments;
  const ids = (list: typeof segments) => list.map((s) => s.segment_id.slice(-1));
  it('shows everything without a filter', () => {
    expect(visibleSegments(segments, { speakers: new Set(), reviewOnly: false })).toHaveLength(5);
  });
  it('filters by selected speakers, including unknown', () => {
    expect(ids(visibleSegments(segments, { speakers: new Set(['spk-2', UNKNOWN_SPEAKER]), reviewOnly: false })))
      .toEqual(['2', '3']);
  });
  it('limits to segments that need attention', () => {
    expect(ids(visibleSegments(segments, { speakers: new Set(), reviewOnly: true }))).toEqual(['3', '4']);
  });
});

describe('groupTurns', () => {
  const segments = transcript('m1').segments;
  const order = new Map(segments.map((s, k) => [s.segment_id, k]));
  const ids = (turns: ReturnType<typeof groupTurns>) =>
    turns.map((t) => t.segments.map((s) => s.segment_id.slice(-1)).join(''));
  it('joins consecutive segments of one speaker', () => {
    expect(ids(groupTurns(segments, order))).toEqual(['01', '2', '3', '4']);
  });
  it('keeps segments apart when filtering removed what was between them', () => {
    expect(ids(groupTurns([segments[0]!, segments[4]!], order))).toEqual(['0', '4']);
  });
});

describe('readingParagraphs', () => {
  const texts = (segments: ReturnType<typeof segment>[]) =>
    readingParagraphs(segments).map((p) => p.map((slice) => slice.text).join(' ').trim());

  it('uses punctuation within a source while retaining its exact text and source reference', () => {
    const source = segment('a', 0, 9, 'Dr. Smith chose the L.E.D. at 3.5 volts. It works! Next?');
    const paragraphs = readingParagraphs([source]);
    expect(texts([source])).toEqual(['Dr. Smith chose the L.E.D. at 3.5 volts.', 'It works!', 'Next?']);
    expect(paragraphs.flat().map((slice) => slice.text).join('')).toBe(source.text);
    expect(paragraphs.flat().every((slice) => slice.segment === source)).toBe(true);
  });

  it('bounds long unpunctuated source text without changing words or inventing timestamps', () => {
    const source = segment('a', 0, 100, 'word '.repeat(190).trim());
    const paragraphs = readingParagraphs([source]);
    expect(paragraphs.length).toBeGreaterThan(3);
    expect(paragraphs.every((p) => p.map((s) => s.text).join('').length <= 240)).toBe(true);
    expect(paragraphs.flat().map((s) => s.text).join('')).toBe(source.text);
    expect(paragraphs.flat().every((s) => s.segment.start_sec === 0 && s.segment.end_sec === 100)).toBe(true);
  });

  it('groups tiny failed fragments and limits their total reading length', () => {
    const sources = Array.from({ length: 180 }, (_, k) => segment(`${k}`, null, null, k % 2 ? 'um' : 'design'));
    const paragraphs = readingParagraphs(sources);
    expect(paragraphs.length).toBeGreaterThan(1);
    expect(paragraphs.length).toBeLessThan(10);
    expect(paragraphs.flat().map((s) => s.segment)).toEqual(sources);
  });

  it('backs up to discourse openings instead of ending a passage on a dangling function word', () => {
    const source = segment('a', null, null,
      'We have been reviewing the design and the options together with the team for several days '
      + 'Um standard parts include the buttons and the wheels and the infrared L.E.D. '
      + 'And we also need a beeper or buzzer or other sort of noise thing for locating the remote '
      + 'So we have some material options Um we can use rubber plastic wood or titanium '
      + "Um I'd recommend against titanium because the case would be heavy");
    const paragraphs = texts([source]);
    expect(paragraphs.length).toBeGreaterThan(1);
    expect(paragraphs.some((p) => p.includes('include the buttons'))).toBe(true);
    expect(paragraphs.some((p) => p.includes('buzzer or other sort'))).toBe(true);
    expect(paragraphs.every((p) => !/\b(the|and|or|because|um)$/i.test(p))).toBe(true);
    expect(readingParagraphs([source]).flat().map((s) => s.text).join('')).toBe(source.text);
  });

  it('uses real adjacent pauses and duration but does not treat untimed speech as silence', () => {
    const phrase = 'We have several useful components to discuss with the team today';
    const first = segment('a', 0, 3, phrase);
    const later = segment('b', 5, 7, 'moving on');
    expect(readingParagraphs([first, later])).toHaveLength(2);
    expect(readingParagraphs([first, segment('u', null, null, 'um'), later])).toHaveLength(1);
    expect(readingParagraphs([first, segment('b', 3, 21, 'continuing')])).toHaveLength(2);
  });
});

describe('sharedFlags and markTone', () => {
  it('lifts only flags present on every segment', () => {
    const both = [segment('a', 0, 1, 'a', { overlap: true }), segment('b', 1, 2, 'b', { overlap: true, uncertain: true })];
    expect(sharedFlags(both).map((f) => f.label)).toEqual(['Overlap']);
    expect(sharedFlags([segment('a', 0, 1, 'a'), segment('b', 1, 2, 'b', { overlap: true })])).toEqual([]);
  });
  it('picks the most urgent tone', () => {
    expect(markTone(segmentFlags(segment('x', 0, 1, 'x', { overlap: true, uncertain: true, needs_review: true }))))
      .toBe('warning');
    expect(markTone(segmentFlags(segment('x', 0, 1, 'x', { overlap: true })))).toBe('info');
    expect(markTone([])).toBeNull();
  });
});


describe('playbackTargets', () => {
  it('uses only preceding reliable source intervals without mutating text, timing or reading passages', () => {
    const segments = [segment('first', null, null, 'Opening.'), segment('anchor', 7, 9, 'Start.'),
      segment('failed1', null, null, 'Next.', { speaker_id: 'spk-2', overlap: true }),
      segment('failed2', null, null, 'Unknown.', { speaker_id: null }),
      segment('invalid', -1, 4, 'Invalid.'), segment('nan', NaN, 8, 'Bad.'),
      segment('reversed', 11, 10, 'Reversed.'), segment('failed-time', 12, 14, 'Failed.', { alignment_status: 'failed' }),
      segment('last', 20, 22, 'Last.')];
    const original = structuredClone(segments);
    const paragraphs = readingParagraphs(segments);
    const targets = playbackTargets(segments);
    expect(targets.has('first')).toBe(false);
    for (const id of ['anchor', 'failed1', 'failed2', 'invalid', 'nan', 'reversed', 'failed-time']) {
      expect(targets.get(id)).toBe(segments[1]);
    }
    expect(targets.get('last')).toBe(segments[8]);
    expect(segments).toEqual(original);
    expect(readingParagraphs(segments)).toEqual(paragraphs);
    const filtered = visibleSegments(segments, { speakers: new Set(['spk-2']), reviewOnly: true });
    expect(filtered.map((segment) => targets.get(segment.segment_id)?.segment_id)).toEqual(['anchor']);
  });
});
