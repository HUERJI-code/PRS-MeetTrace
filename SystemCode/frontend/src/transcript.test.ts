import { describe, expect, it } from 'vitest';
import { segment, transcript } from './test/fixtures';
import {
  UNKNOWN_SPEAKER, activeIds, groupTurns, markTone, segmentFlags, sharedFlags, speakerInfo, visibleSegments,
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
