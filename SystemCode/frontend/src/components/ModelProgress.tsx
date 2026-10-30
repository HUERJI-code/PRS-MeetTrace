import { useEffect, useState } from 'react';
import { api, type ModelStartupStatus } from '../api/client';
import { formatBytes } from '../format';
import { Banner } from '../ui';
const messages: Record<ModelStartupStatus['state'], string> = {
  preparing: 'Preparing speech models. Recordings cannot be processed yet and remain queued.',
  downloading: 'Downloading speech models. Recordings cannot be processed until download, verification and runtime loading finish.',
  verifying: 'Verifying speech models. Recordings remain queued until the models are ready.',
  loading: 'Loading and checking the model runtime. Recordings remain queued.',
  ready: 'Speech models are ready. Queued recordings can now be processed.',
  disabled: 'Speech processing is not connected on this server yet. Uploaded recordings are decoded and then wait in the queue.',
  failed: 'Model preparation failed or was cancelled. Recordings remain queued; the server operator must inspect the setup and restart.',
};
export default function ModelProgress() {
  const [status, setStatus] = useState<ModelStartupStatus | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api.modelStatus();
        if (!active) return;
        setStatus(next); setFailed(false);
        if (!['disabled', 'failed', 'ready'].includes(next.state)) timer = setTimeout(poll, 1000);
      } catch {
        if (!active) return;
        setFailed(true); timer = setTimeout(poll, 3000);
      }
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, []);
  if (failed) return <Banner tone="warning">Model preparation status is unavailable. Retrying automatically.</Banner>;
  if (!status) return null;
  const total = status.total_bytes;
  return <Banner tone={status.state === 'failed' ? 'danger' : 'info'}>
    <span>{messages[status.state]}</span>
    {status.state === 'downloading' && total !== null && total > 0 && <span className="model-progress">
      <progress aria-label="Speech model download" value={status.downloaded_bytes} max={total} />
      <span>{formatBytes(status.downloaded_bytes)} / {formatBytes(total)} · {Math.min(100, Math.floor(status.downloaded_bytes / total * 100))}% downloaded</span>
    </span>}
  </Banner>;
}
