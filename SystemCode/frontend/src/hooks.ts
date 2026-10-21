import { useCallback, useEffect, useMemo, useRef, useState, type AudioHTMLAttributes, type RefObject } from 'react';
import { ApiError, api, describeError } from './api/client';
import type { HealthResponse, SummaryResult, TranscriptResult } from './api/contracts';

export type Load<T> = { state: 'loading' } | { state: 'ready'; value: T } | { state: 'error'; error: ApiError };

export function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError('invalid_response', describeError('invalid_response'), null);
}

/** Server health once per mount; used for the "processing not connected" notice. */
export function useHealth(): Load<HealthResponse> {
  const [health, setHealth] = useState<Load<HealthResponse>>({ state: 'loading' });
  useEffect(() => {
    let active = true;
    api.health().then(
      (value) => active && setHealth({ state: 'ready', value }),
      (error: unknown) => active && setHealth({ state: 'error', error: asApiError(error) }),
    );
    return () => { active = false; };
  }, []);
  return health;
}

export type Revisioned<T> = { load: Load<T> | null; reload: () => void };

/**
 * A versioned result, fetched once per revision; null while there is none.
 * `reload` repeats a failed request.
 */
function useRevisioned<T>(fetcher: (meetingId: string) => Promise<T>, meetingId: string,
                          revision: number | null): Revisioned<T> {
  const [load, setLoad] = useState<Load<T> | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (revision === null) { setLoad(null); return; }
    let active = true;
    setLoad({ state: 'loading' });
    fetcher(meetingId).then(
      (value) => active && setLoad({ state: 'ready', value }),
      (error: unknown) => active && setLoad({ state: 'error', error: asApiError(error) }),
    );
    return () => { active = false; };
  }, [fetcher, meetingId, revision, attempt]);
  const reload = useCallback(() => setAttempt((k) => k + 1), []);
  return { load, reload };
}

export const useTranscript = (meetingId: string, revision: number | null): Revisioned<TranscriptResult> =>
  useRevisioned(api.transcript, meetingId, revision);

/** Pass the summary revision only while summary_status is completed; other states have nothing to fetch. */
export const useSummary = (meetingId: string, revision: number | null): Revisioned<SummaryResult> =>
  useRevisioned(api.summary, meetingId, revision);

export type Player = {
  ref: RefObject<HTMLAudioElement>;
  /** Seconds on the original recording timeline. */
  time: number;
  playing: boolean;
  /** True once the user has played or sought; before that nothing is highlighted. */
  started: boolean;
  failed: boolean;
  seek: (seconds: number, play?: boolean) => void;
  toggle: () => void;
  /** Spread onto the <audio> element so its state drives the UI. */
  events: AudioHTMLAttributes<HTMLAudioElement>;
};

/** State and controls for one <audio> element; the element itself stays authoritative. */
export function usePlayer(): Player {
  const ref = useRef<HTMLAudioElement>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [started, setStarted] = useState(false);
  const [failed, setFailed] = useState(false);

  const play = useCallback((audio: HTMLAudioElement) => {
    // play() rejects when the browser blocks playback or the source fails; the error event reports the latter.
    Promise.resolve(audio.play()).catch(() => setPlaying(false));
  }, []);

  const seek = useCallback((seconds: number, andPlay = false) => {
    const audio = ref.current;
    if (!audio) return;
    const target = Math.max(0, seconds);
    audio.currentTime = target;
    setTime(target);
    setStarted(true);
    if (andPlay) play(audio);
  }, [play]);

  const toggle = useCallback(() => {
    const audio = ref.current;
    if (!audio) return;
    if (audio.paused) { setStarted(true); play(audio); } else audio.pause();
  }, [play]);

  const events = useMemo<AudioHTMLAttributes<HTMLAudioElement>>(() => ({
    onTimeUpdate: (event) => setTime(event.currentTarget.currentTime),
    // Playback can also start outside the UI, e.g. from media keys.
    onPlay: () => { setPlaying(true); setStarted(true); },
    onPause: () => setPlaying(false),
    onEnded: () => setPlaying(false),
    onLoadedMetadata: () => setFailed(false),
    onError: () => { setFailed(true); setPlaying(false); },
  }), []);

  return { ref, time, playing, started, failed, seek, toggle, events };
}
