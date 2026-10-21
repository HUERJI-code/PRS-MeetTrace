import type { ProcessingStatus } from './api/contracts';
import type { Tone } from './ui';

type Stage = ProcessingStatus['stage'];

/** Pipeline order as the backend reports it; 'done' is the terminal marker, not a step. */
export const PIPELINE: Exclude<Stage, 'done'>[] = ['upload', 'audio', 'vad', 'asr', 'alignment', 'speaker', 'transcript', 'summary'];

const STAGES: Record<Stage, string> = {
  upload: 'upload',
  audio: 'audio preparation',
  vad: 'speech detection',
  asr: 'speech recognition',
  alignment: 'word alignment',
  speaker: 'speaker analysis',
  transcript: 'transcript merge',
  summary: 'summary',
  done: 'done',
};

const LABELS: Record<ProcessingStatus['status'], string> = {
  queued: 'Queued',
  processing: 'Processing',
  completed: 'Completed',
  partial_success: 'Partial success',
  failed: 'Failed',
};

const TONES: Record<ProcessingStatus['status'], Tone> = {
  queued: 'neutral',
  processing: 'info',
  completed: 'success',
  partial_success: 'warning',
  failed: 'danger',
};

export function stageLabel(stage: Stage): string {
  return STAGES[stage];
}

export function statusLabel(status: ProcessingStatus['status']): string {
  return LABELS[status];
}

export function statusTone(status: ProcessingStatus['status']): Tone {
  return TONES[status];
}

/** Queued and processing records can still change; everything else is final for this request. */
export function isActive(p: ProcessingStatus): boolean {
  return p.status === 'queued' || p.status === 'processing';
}

/** Status plus the stage it is waiting at or failed in; partial success means the transcript is kept. */
export function statusDetail(p: ProcessingStatus): string {
  if (p.status === 'completed') return 'Transcript and summary ready';
  if (p.status === 'partial_success') return 'Transcript ready; summary failed';
  if (p.status === 'failed') return `Failed at ${stageLabel(p.stage)}`;
  return `${p.status === 'queued' ? 'Waiting for' : 'Running'} ${stageLabel(p.stage)}`;
}

/** Status polling: quick right after a change, then back off; reset whenever status or stage moves. */
export const POLL_DELAYS_MS = [1000, 2000, 2000, 3000, 5000, 8000, 10000];

export type StepState = 'done' | 'current' | 'failed' | 'pending';

/** Per-step state for the stage list. No percentages: the backend does not measure them. */
export function stepStates(p: ProcessingStatus): StepState[] {
  if (p.stage === 'done') return PIPELINE.map(() => 'done');
  const at = PIPELINE.indexOf(p.stage);
  const failed = p.status === 'failed' || p.status === 'partial_success';
  return PIPELINE.map((_, k) => (k < at ? 'done' : k > at ? 'pending' : failed ? 'failed' : 'current'));
}
