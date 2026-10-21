import type { ProcessingStatus } from '../api/contracts';
import { statusDetail, statusLabel, statusTone } from '../status';
import { Badge } from '../ui';

export default function StatusBadge({ processing }: { processing: ProcessingStatus }) {
  return (
    <Badge tone={statusTone(processing.status)} title={statusDetail(processing)}>
      {statusLabel(processing.status)}
    </Badge>
  );
}
