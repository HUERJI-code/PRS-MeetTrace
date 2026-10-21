import { useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
import { MessageSquareText, RotateCw, SearchX } from 'lucide-react';
import { useReducedMotion } from 'motion/react';
import { describeError } from '../api/client';
import type { AudioRecord, Segment, TranscriptResult } from '../api/contracts';
import { formatTime } from '../format';
import { usePlayer, type Load } from '../hooks';
import {
  activeIds, isTimed, needsAttention, segmentFlags, speakerInfo, speakerKey, visibleSegments, type SpeakerInfo,
} from '../transcript';
import { Badge, Banner, Button, Card, EmptyState, Spinner } from '../ui';
import AudioPlayer, { type Span } from './AudioPlayer';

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
    </div>
  );
}

function SegmentRow({ segment, speaker, continued, active, onPlay }: {
  segment: Segment; speaker: SpeakerInfo; continued: boolean; active: boolean; onPlay: (segment: Segment) => void;
}) {
  const timed = isTimed(segment);
  const flags = segmentFlags(segment);
  const onClick = (event: MouseEvent) => {
    // Keep text selectable: a drag that selects words must not jump the playback.
    if (window.getSelection()?.toString() && !(event.target as HTMLElement).closest('button')) return;
    if (timed) onPlay(segment);
  };
  return (
    <li className={['segment', speaker.colorClass, continued && 'continued', active && 'active', !timed && 'untimed']
          .filter(Boolean).join(' ')}
        aria-current={active || undefined} onClick={onClick}>
      {/* The time button is the keyboard entry point; its click bubbles to the row handler. */}
      <button type="button" className="segment-time mono" disabled={!timed}
              aria-label={timed ? `Play from ${formatTime(segment.start_sec!)}` : 'No timing available'}>
        {timed ? formatTime(segment.start_sec!) : '–'}
      </button>
      <div>
        {(!continued || flags.length > 0) && (
          <div className="segment-head">
            <span className={`speaker${continued ? ' sr-only' : ''}`}><span className="swatch" aria-hidden />{speaker.label}</span>
            {flags.map((flag) => <Badge key={flag.label} tone={flag.tone} title={flag.title}>{flag.label}</Badge>)}
          </div>
        )}
        {continued && flags.length === 0 && <span className="sr-only">{speaker.label}: </span>}
        <p>{segment.text}</p>
      </div>
    </li>
  );
}

function TranscriptBody({ transcript, record }: { transcript: TranscriptResult; record: AudioRecord | null }) {
  const player = usePlayer();
  const reduceMotion = useReducedMotion();
  const listRef = useRef<HTMLOListElement>(null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [reviewOnly, setReviewOnly] = useState(false);
  const [follow, setFollow] = useState(true);

  const speakers = useMemo(() => speakerInfo(transcript), [transcript]);
  const byKey = useMemo(() => new Map(speakers.map((speaker) => [speaker.key, speaker])), [speakers]);
  const visible = useMemo(() => visibleSegments(transcript.segments, { speakers: selected, reviewOnly }),
    [transcript.segments, selected, reviewOnly]);
  const reviewCount = useMemo(() => transcript.segments.filter(needsAttention).length, [transcript.segments]);
  const active = useMemo(() => (player.started ? activeIds(transcript.segments, player.time) : new Set<string>()),
    [transcript.segments, player.started, player.time]);
  const spans = useMemo<Span[]>(() => transcript.segments.filter(isTimed).map((segment) => ({
    id: segment.segment_id,
    start: segment.start_sec,
    end: segment.end_sec,
    colorClass: byKey.get(speakerKey(segment))?.colorClass ?? 'spk-unknown',
    dim: selected.size > 0 && !selected.has(speakerKey(segment)),
  })), [transcript.segments, byKey, selected]);

  const firstActive = visible.find((segment) => active.has(segment.segment_id))?.segment_id;
  useEffect(() => {
    if (!follow || !player.playing || !firstActive) return;
    listRef.current?.querySelector('.segment.active')
      ?.scrollIntoView?.({ block: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' });
  }, [follow, player.playing, firstActive, reduceMotion]);

  const toggleSpeaker = (key: string) => setSelected((current) => {
    const next = new Set(current);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  const duration = record?.duration_sec ?? transcript.duration_sec;
  const fallback: SpeakerInfo = { key: '', label: 'Unknown speaker', colorClass: 'spk-unknown', seconds: 0 };

  return (
    <div className="stack">
      <AudioPlayer player={player} src={record?.audio_url ?? null} duration={duration} spans={spans} />
      <Card flush title="Transcript"
            actions={<span className="subtle">Revision {transcript.transcript_revision} · {transcript.model_version}</span>}>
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
                {visible.map((segment, k) => (
                  <SegmentRow key={segment.segment_id} segment={segment}
                              speaker={byKey.get(speakerKey(segment)) ?? fallback}
                              continued={k > 0 && speakerKey(visible[k - 1]!) === speakerKey(segment)}
                              active={active.has(segment.segment_id)}
                              onPlay={(target) => player.seek(target.start_sec!, true)} />
                ))}
              </ol>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

/** Player and transcript for the current revision; loading and errors stay inside the card. */
export default function TranscriptPanel({ load, record, onRetry }:
  { load: Load<TranscriptResult>; record: AudioRecord | null; onRetry: () => void }) {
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
  return <TranscriptBody key={load.value.transcript_revision} transcript={load.value} record={record} />;
}
