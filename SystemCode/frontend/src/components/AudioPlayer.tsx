import { useRef, type KeyboardEvent, type PointerEvent } from 'react';
import { Pause, Play } from 'lucide-react';
import { formatTime } from '../format';
import type { Player } from '../hooks';
import { Button, Card } from '../ui';

/** One colored stretch of the speaker timeline. */
export type Span = { id: string; start: number; end: number; colorClass: string; dim: boolean };

const KEY_STEPS: Record<string, number> = { ArrowLeft: -5, ArrowRight: 5, PageDown: -30, PageUp: 30 };

function Timeline({ duration, time, spans, onSeek }:
  { duration: number; time: number; spans: Span[]; onSeek: (seconds: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const percent = (seconds: number) => `${duration > 0 ? Math.min(100, (seconds / duration) * 100) : 0}%`;
  const clamp = (seconds: number) => Math.min(Math.max(seconds, 0), duration);

  const fromPointer = (event: PointerEvent<HTMLDivElement>) => {
    const box = ref.current!.getBoundingClientRect();
    if (box.width > 0) onSeek(clamp(((event.clientX - box.left) / box.width) * duration));
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    let target: number | null = null;
    if (event.key in KEY_STEPS) target = time + KEY_STEPS[event.key]!;
    else if (event.key === 'Home') target = 0;
    else if (event.key === 'End') target = duration;
    if (target === null) return;
    event.preventDefault();
    onSeek(clamp(target));
  };

  return (
    <div
      ref={ref}
      className="timeline"
      role="slider"
      tabIndex={0}
      aria-label="Seek"
      aria-valuemin={0}
      aria-valuemax={Math.round(duration)}
      aria-valuenow={Math.round(time)}
      aria-valuetext={`${formatTime(time)} of ${formatTime(duration)}`}
      onPointerDown={(event) => { event.currentTarget.setPointerCapture?.(event.pointerId); fromPointer(event); }}
      onPointerMove={(event) => { if (event.currentTarget.hasPointerCapture?.(event.pointerId)) fromPointer(event); }}
      onKeyDown={onKeyDown}
    >
      {spans.map((span) => (
        <span key={span.id} className={`span ${span.colorClass}${span.dim ? ' dim' : ''}`}
              style={{ left: percent(span.start), width: percent(span.end - span.start) }} />
      ))}
      <span className="head" style={{ left: percent(time) }} />
    </div>
  );
}

/**
 * Compact player: play/pause plus a speaker-colored timeline that doubles as the seek bar.
 * `duration` comes from the AudioRecord, which is authoritative for the recording timeline.
 */
export default function AudioPlayer({ player, src, duration, spans }:
  { player: Player; src: string | null; duration: number; spans: Span[] }) {
  return (
    <Card className="player" label="Playback">
      <audio ref={player.ref} src={src ?? undefined} preload="metadata" {...player.events} />
      <Button variant="primary" className="play-button" icon={player.playing ? Pause : Play}
              aria-label={player.playing ? 'Pause' : 'Play'} disabled={!src || player.failed} onClick={player.toggle} />
      <div className="grow">
        <Timeline duration={duration} time={player.time} spans={spans} onSeek={(seconds) => player.seek(seconds)} />
        <div className="times mono">
          <span>{formatTime(player.time)}</span>
          {player.failed ? <span>The recording cannot be played.</span> : <span>{formatTime(duration)}</span>}
        </div>
      </div>
    </Card>
  );
}
