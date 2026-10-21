import { useState } from 'react';
import { Download } from 'lucide-react';
import { api } from '../api/client';
import { asApiError } from '../hooks';
import { FORMATS, exportErrorMessage, startDownload, type ExportFormat } from '../exporting';
import { Banner, Button, Card } from '../ui';

/**
 * Downloads exactly the revisions on screen. The summary can be included only while it is the
 * current completed one; otherwise the export holds the transcript alone, never an older summary.
 */
export default function ExportCard({ meetingId, transcriptRevision, summaryRevision, summaryNote }: {
  meetingId: string; transcriptRevision: number; summaryRevision: number | null; summaryNote: string;
}) {
  const [format, setFormat] = useState<ExportFormat>('txt');
  const [withSummary, setWithSummary] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const includeSummary = withSummary && summaryRevision !== null;

  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.exportMeeting(meetingId, {
        format, transcript_revision: transcriptRevision, summary_revision: includeSummary ? summaryRevision : null,
      });
      startDownload(result.download_url);
    } catch (raw) {
      setError(exportErrorMessage(asApiError(raw)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Export">
      <div className="stack export">
        <div className="chips" role="group" aria-label="Format">
          {FORMATS.map((option) => (
            <button key={option.value} type="button" className="chip" aria-pressed={format === option.value}
                    title={option.hint} onClick={() => setFormat(option.value)}>
              {option.label}
            </button>
          ))}
        </div>
        <p className="subtle">{FORMATS.find((option) => option.value === format)!.hint}</p>
        <label className={`check${summaryRevision === null ? ' disabled' : ''}`}>
          <input type="checkbox" checked={includeSummary} disabled={summaryRevision === null}
                 onChange={(event) => setWithSummary(event.target.checked)} />
          <span>
            Include summary
            {summaryRevision === null && <span className="subtle"> · {summaryNote}</span>}
          </span>
        </label>
        <Button variant="primary" icon={Download} disabled={busy} onClick={download}>
          {busy ? 'Preparing…' : 'Download'}
        </Button>
        {error && <Banner tone="danger">{error}</Banner>}
        <p className="subtle mono">
          Transcript revision {transcriptRevision}{includeSummary ? ` · summary revision ${summaryRevision}` : ''}
        </p>
      </div>
    </Card>
  );
}
