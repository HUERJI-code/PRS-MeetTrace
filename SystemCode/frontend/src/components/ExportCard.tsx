import { useState } from 'react';
import { Download } from 'lucide-react';
import { api } from '../api/client';
import { asApiError } from '../hooks';
import { FORMATS, exportErrorMessage, startDownload, type ExportFormat } from '../exporting';
import { Banner, Button, Card } from '../ui';

/**
 * Downloads the dialogue and complete current summary for the revisions on screen.
 * Without a current completed summary, the download holds the transcript alone.
 */
export default function ExportCard({ meetingId, transcriptRevision, summaryRevision, summaryNote }: {
  meetingId: string; transcriptRevision: number; summaryRevision: number | null; summaryNote: string;
}) {
  const [format, setFormat] = useState<ExportFormat>('txt');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const includeSummary = summaryRevision !== null;

  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.exportMeeting(meetingId, {
        format, transcript_revision: transcriptRevision, summary_revision: includeSummary ? summaryRevision : null,
      });
      if (!/\/exports\/readable-v1-(txt|json)-t[1-9][0-9]*(?:-s[1-9][0-9]*)?$/.test(result.download_url)) {
        setError('Restart the backend to use the simplified download format.');
        return;
      }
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
        <p className="subtle">{includeSummary ? 'Includes the complete current summary.' : `Transcript only · ${summaryNote}`}</p>
        <Button variant="primary" icon={Download} disabled={busy} onClick={download}>
          {busy ? 'Preparing…' : 'Download'}
        </Button>
        {error && <Banner tone="danger">{error}</Banner>}
      </div>
    </Card>
  );
}
