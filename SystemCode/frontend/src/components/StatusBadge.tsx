import type { ProcessingStatus } from '../api/contracts';
import { statusDetail } from '../status';

const LABELS: Record<ProcessingStatus['status'], string> = {
  queued: 'Queued',
  processing: 'Processing',
  completed: 'Completed',
  partial_success: 'Partial success',
  failed: 'Failed',
};

export default function StatusBadge({ processing }: { processing: ProcessingStatus }) {
  return (
    <span className={`badge badge-${processing.status}`} title={statusDetail(processing)}>
      {LABELS[processing.status]}
    </span>
  );
}
