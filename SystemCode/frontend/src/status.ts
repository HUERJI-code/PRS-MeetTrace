import type { ProcessingStatus } from './api/contracts';

const STAGES: Record<ProcessingStatus['stage'], string> = {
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

export function stageLabel(stage: ProcessingStatus['stage']): string {
  return STAGES[stage];
}

/** Status plus the stage it is waiting at or failed in; partial success means the transcript is kept. */
export function statusDetail(p: ProcessingStatus): string {
  if (p.status === 'completed') return 'Transcript and summary ready';
  if (p.status === 'partial_success') return 'Transcript ready; summary failed';
  if (p.status === 'failed') return `Failed at ${stageLabel(p.stage)}`;
  return `${p.status === 'queued' ? 'Waiting for' : 'Running'} ${stageLabel(p.stage)}`;
}
