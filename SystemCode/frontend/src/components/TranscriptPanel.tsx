import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { MessageSquareText, RotateCw, SearchX } from 'lucide-react';
import { useReducedMotion } from 'motion/react';
import { describeError } from '../api/client';
import type { AudioRecord, Segment, TranscriptResult } from '../api/contracts';
import { formatSegmentTime, formatTime } from '../format';
import { usePlayer, type Load } from '../hooks';
import { isMockVersion } from '../summary';
import {
  activeIds, groupTurns, isReliable, playbackTargets, markTone, needsAttention, readingParagraphs, segmentFlags, sharedFlags, speakerInfo, speakerKey,
  visibleSegments, type SpeakerInfo, type TimedSegment, type Turn,
} from '../transcript';
import { Badge, Banner, Button, Card, EmptyState, Spinner } from '../ui';
import AudioPlayer, { type Span } from './AudioPlayer';
import SummaryCard, { type SummaryProps } from './SummaryCard';

function Filters({ speakers, selected, onToggle, onClear, reviewCount, reviewOnly, onReviewOnly, follow, onFollow }: {
  speakers: SpeakerInfo[]; selected: ReadonlySet<string>; onToggle: (key: string) => void; onClear: () => void;
  reviewCount: number; reviewOnly: boolean; onReviewOnly: () => void; follow: boolean; onFollow: () => void;
}) {
  return (
    <div className="transcript-tools">
      <div className="chips" role="group" aria-label="Filter by speaker">
        <button type="button" className="chip" aria-pressed={selected.size === 0} onClick={onClear}>All speakers</button>
        {speakers.map((speaker) => (
          <button key={speaker.key} type="button" className={`chip ${speaker.colorClass}`}
                  aria-pressed={selected.has(speaker.key)} onClick={() => onToggle(speaker.key)}>
            <span className="swatch" aria-hidden />
            {speaker.label}
            <span className="count">{formatTime(speaker.seconds)}</span>
          </button>
        ))}
      </div>
      <div className="chips">
        {reviewCount > 0 && (
          <button type="button" className="chip chip-review" aria-pressed={reviewOnly} onClick={onReviewOnly}>
            Needs review <span className="count">{reviewCount}</span>
          </button>
        )}
        <button type="button" className="chip" aria-pressed={follow} onClick={onFollow}>Follow playback</button>
      </div>
      {reviewCount > 0 && (
        <p className="subtle review-hint">
          Dotted underlines mark words to check. Hover for the reason, or use Needs review to list them.
        </p>
      )}
    </div>
  );
}

/**
 * One segment inside a turn. Timed segments play from their start; flags that do not cover the whole
 * turn are shown as an underline on these words, with the reason in the tooltip and for screen readers.
 */
function SegmentText({ segment, target, text, hidden, active, focused, onPlay }: {
  segment: Segment; target: TimedSegment | undefined; text: string; hidden: ReadonlySet<string>; active: boolean; focused: boolean;
  onPlay: (segment: TimedSegment) => void;
}) {
  const flags = segmentFlags(segment);
  const own = flags.filter((flag) => !hidden.has(flag.label));
  const tone = isReliable(segment) ? markTone(own) : null;
  const play = () => {
    // Keep text selectable: a drag that selects words must not jump the playback.
    if (target && !window.getSelection()?.toString()) onPlay(target);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (!target || (event.key !== 'Enter' && event.key !== ' ')) return;
    event.preventDefault();
    onPlay(target);
  };
  const timed = isReliable(segment);
  const timing = timed
    ? `${formatSegmentTime(segment.start_sec)}–${formatSegmentTime(segment.end_sec)}`
    : target ? `No timing available for these words. Approximate playback starts at the previous passage (${formatSegmentTime(target.start_sec)}).` : 'No timing available';
  const description = [timing, ...flags.map((flag) => flag.title)].join(' ');
  return (
    <span className={['seg', tone && `mark-${tone}`, active && 'active', focused && 'focused', !target && 'untimed']
                       .filter(Boolean).join(' ')}
          data-segment-id={segment.segment_id} aria-current={active || undefined}
          role={target ? 'button' : undefined} tabIndex={target ? 0 : undefined}
          title={description} aria-description={description} onClick={play} onKeyDown={onKeyDown}>
      {text}
      {own.length > 0 && <span className="sr-only"> ({own.map((flag) => flag.label).join(', ')})</span>}
    </span>
  );
}

function TurnRow({ turn, targets, speaker, active, focusId, onPlay }: {
  turn: Turn; targets: ReadonlyMap<string, TimedSegment>; speaker: SpeakerInfo; active: ReadonlySet<string>; focusId: string | undefined;
  onPlay: (segment: TimedSegment) => void;
}) {
  const firstSource = turn.segments.find((segment) => targets.has(segment.segment_id));
  const first = firstSource && targets.get(firstSource.segment_id);
  const approximate = firstSource && !isReliable(firstSource);
  const shared = sharedFlags(turn.segments);
  const hidden = new Set(shared.map((flag) => flag.label));
  const ids = turn.segments.map((segment) => segment.segment_id);
  const paragraphs = useMemo(() => readingParagraphs(turn.segments), [turn.segments]);
  return (
    <li className={['segment', speaker.colorClass, ids.some((id) => active.has(id)) && 'active',
                    ids.includes(focusId ?? '') && 'focused'].filter(Boolean).join(' ')}>
      <button type="button" className="segment-time mono" disabled={!first} onClick={() => first && onPlay(first)}
              title={approximate ? 'Approximate playback starts at the previous passage.' : undefined}
              aria-label={first ? `${approximate ? 'Approximate playback from previous passage at' : 'Play from'} ${formatTime(first.start_sec)}` : 'No timing available'}>
        {first ? formatTime(first.start_sec) : '–'}
      </button>
      <div>
        <div className="segment-head">
          <span className="speaker"><span className="swatch" aria-hidden />{speaker.label}</span>
          {shared.map((flag) => <Badge key={flag.label} tone={flag.tone} title={flag.title}>{flag.label}</Badge>)}
        </div>
        {paragraphs.map((paragraph, paragraphIndex) => (
          <p className="transcript-passage" key={paragraphIndex}>
            {paragraph.map(({ segment, text }, k) => (
              <Fragment key={`${segment.segment_id}-${k}`}>
                {k > 0 && ' '}
                <SegmentText segment={segment} target={targets.get(segment.segment_id)} text={text} hidden={hidden} active={active.has(segment.segment_id)}
                             focused={segment.segment_id === focusId} onPlay={onPlay} />
              </Fragment>
            ))}
          </p>
        ))}
      </div>
    </li>
  );
}

function TranscriptBody({ transcript, record, summary }:
  { transcript: TranscriptResult; record: AudioRecord | null; summary: SummaryProps | null }) {
  const player = usePlayer();
  const reduceMotion = useReducedMotion();
  const listRef = useRef<HTMLOListElement>(null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [reviewOnly, setReviewOnly] = useState(false);
  const [follow, setFollow] = useState(true);
  // The segment a summary source pointed at; `n` makes a repeated click scroll again.
  const [focus, setFocus] = useState<{ id: string; n: number } | null>(null);

  const speakers = useMemo(() => speakerInfo(transcript), [transcript]);
  const byKey = useMemo(() => new Map(speakers.map((speaker) => [speaker.key, speaker])), [speakers]);
  const byId = useMemo(() => new Map(transcript.segments.map((segment) => [segment.segment_id, segment])),
    [transcript.segments]);
  const targets = useMemo(() => playbackTargets(transcript.segments), [transcript.segments]);
  const visible = useMemo(() => visibleSegments(transcript.segments, { speakers: selected, reviewOnly }),
    [transcript.segments, selected, reviewOnly]);
  const order = useMemo(() => new Map(transcript.segments.map((segment, k) => [segment.segment_id, k])),
    [transcript.segments]);
  const turns = useMemo(() => groupTurns(visible, order), [visible, order]);
  const reviewCount = useMemo(() => transcript.segments.filter(needsAttention).length, [transcript.segments]);
  const active = useMemo(() => (player.started ? activeIds(transcript.segments.filter(isReliable), player.time) : new Set<string>()),
    [transcript.segments, player.started, player.time]);
  const spans = useMemo<Span[]>(() => transcript.segments.filter(isReliable).map((segment) => ({
    id: segment.segment_id,
    start: segment.start_sec,
    end: segment.end_sec,
    colorClass: byKey.get(speakerKey(segment))?.colorClass ?? 'spk-unknown',
    dim: selected.size > 0 && !selected.has(speakerKey(segment)),
  })), [transcript.segments, byKey, selected]);

  const firstActive = visible.find((segment) => active.has(segment.segment_id))?.segment_id;
  const focusId = focus?.id;
  const focusedAnchorActive = !!focusId && active.has(targets.get(focusId)?.segment_id ?? '');
  useEffect(() => {
    // A summary source already centred this segment; a second smooth scroll would cancel that one.
    if (!follow || !player.playing || !firstActive || firstActive === focusId || focusedAnchorActive) return;
    listRef.current?.querySelector('.seg.active')
      ?.scrollIntoView?.({ block: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' });
  }, [follow, player.playing, firstActive, focusId, reduceMotion, focusedAnchorActive]);

  useEffect(() => {
    if (!focus) return;
    const rows = listRef.current?.querySelectorAll<HTMLElement>('[data-segment-id]') ?? [];
    [...rows].find((row) => row.dataset.segmentId === focus.id)
      ?.scrollIntoView?.({ block: 'center', behavior: reduceMotion ? 'auto' : 'smooth' });
  }, [focus, reduceMotion]);

  /** Summary source: show the cited segment (clearing filters that hide it) and play it when timed. */
  const showSource = (segmentId: string) => {
    const segment = byId.get(segmentId);
    if (!segment) return;
    if (!visible.includes(segment)) { setSelected(new Set()); setReviewOnly(false); }
    setFocus((current) => ({ id: segmentId, n: (current?.n ?? 0) + 1 }));
    const target = targets.get(segmentId);
    if (target) player.seek(target.start_sec, true);
  };

  const toggleSpeaker = (key: string) => setSelected((current) => {
    const next = new Set(current);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  const duration = record?.duration_sec ?? transcript.duration_sec;
  const fallback: SpeakerInfo = { key: '', label: 'Unknown speaker', colorClass: 'spk-unknown', seconds: 0 };

  return (
    <div className="stack">
      {summary && summary.state !== 'none' && (
        <SummaryCard summary={summary} transcriptRevision={transcript.transcript_revision} segments={byId} targets={targets}
                     playbackAvailable={!!record?.audio_url && !player.failed} onSource={showSource} />
      )}
      <AudioPlayer player={player} src={record?.audio_url ?? null} duration={duration} spans={spans} />
      <Card flush title="Transcript"
            actions={
              <span className="card-actions">
                {isMockVersion(transcript.model_version) && <Badge tone="warning">Mock transcript</Badge>}
                <span className="subtle">Revision {transcript.transcript_revision} · {transcript.model_version}</span>
              </span>
            }>
        {transcript.segments.length === 0 ? (
          <EmptyState icon={MessageSquareText} title="No speech detected">This recording has no transcribed speech.</EmptyState>
        ) : (
          <>
            <Filters speakers={speakers} selected={selected} onToggle={toggleSpeaker} onClear={() => setSelected(new Set())}
                     reviewCount={reviewCount} reviewOnly={reviewOnly} onReviewOnly={() => setReviewOnly((on) => !on)}
                     follow={follow} onFollow={() => setFollow((on) => !on)} />
            {visible.length === 0 ? (
              <EmptyState icon={SearchX} title="No segments match these filters" />
            ) : (
              <ol className="segments" ref={listRef}>
                {turns.map((turn) => (
                  <TurnRow key={turn.segments[0]!.segment_id} turn={turn} targets={targets} speaker={byKey.get(turn.key) ?? fallback}
                           active={active} focusId={focusId}
                           onPlay={(target) => { setFocus(null); player.seek(target.start_sec, true); }} />
                ))}
              </ol>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

/** Summary, player and transcript for the current revision; loading and errors stay inside the cards. */
export default function TranscriptPanel({ load, record, onRetry, summary = null }: {
  load: Load<TranscriptResult>; record: AudioRecord | null; onRetry: () => void; summary?: SummaryProps | null;
}) {
  if (load.state === 'loading') {
    return <Card title="Transcript"><EmptyState icon={MessageSquareText} title="Loading transcript"><Spinner /></EmptyState></Card>;
  }
  if (load.state === 'error') {
    return (
      <Card title="Transcript" actions={<Button icon={RotateCw} onClick={onRetry}>Try again</Button>}>
        <Banner tone="danger">{describeError(load.error.code)}</Banner>
      </Card>
    );
  }
  // A new revision gets fresh filters and playback state.
  return <TranscriptBody key={load.value.transcript_revision} transcript={load.value} record={record} summary={summary} />;
}
