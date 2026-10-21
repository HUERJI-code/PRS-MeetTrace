import { Check, X } from 'lucide-react';
import type { ProcessingStatus } from '../api/contracts';
import { PIPELINE, stageLabel, stepStates } from '../status';
import { Spinner } from '../ui';

export default function StageList({ processing }: { processing: ProcessingStatus }) {
  const states = stepStates(processing);
  const running = processing.status === 'processing';
  return (
    <ol className="stages">
      {PIPELINE.map((stage, k) => {
        const state = states[k]!;
        return (
          <li key={stage} className={`stage ${state}`} aria-current={state === 'current' ? 'step' : undefined}>
            <span className="dot" aria-hidden>
              {state === 'done' && <Check size={13} strokeWidth={3} />}
              {state === 'failed' && <X size={13} strokeWidth={3} />}
              {state === 'current' && running && <Spinner label="Running" />}
            </span>
            <span>{stageLabel(stage)[0]!.toUpperCase() + stageLabel(stage).slice(1)}</span>
            <span className="sr-only">{state}</span>
          </li>
        );
      })}
    </ol>
  );
}
