import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Download, FileQuestion } from 'lucide-react';
import { ApiError, api, describeError } from '../api/client';
import type { AudioRecord, ProcessingStatus } from '../api/contracts';
import StageList from '../components/StageList';
import StatusBadge from '../components/StatusBadge';
import ExportCard from '../components/ExportCard';
import TranscriptPanel from '../components/TranscriptPanel';
import { formatBytes, formatTime } from '../format';
import { asApiError, useHealth, useSummary, useTranscript } from '../hooks';
import { POLL_DELAYS_MS, isActive } from '../status';
import { summaryState, summaryUnavailableNote } from '../summary';
import { Badge, Banner, Button, Card, EmptyState, FadeIn, PageHeader, Spinner } from '../ui';

type Poll = { status: ProcessingStatus | null; error: ApiError | null };

/**
 * Polls with backoff until the status is terminal. `restart` resumes polling after an action that
 * reopens a finished meeting (a summary retry), optionally showing the status that action returned.
 */
function useStatusPolling(meetingId: string): Poll & { restart: (next?: ProcessingStatus) => void } {
  const [poll, setPoll] = useState<Poll>({ status: null, error: null });
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    setPoll({ status: null, error: null });
  }, [meetingId]);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let lastKey = '';
    const schedule = () => {
      const delay = POLL_DELAYS_MS[Math.min(attempt, POLL_DELAYS_MS.length - 1)]!;
      attempt += 1;
      timer = setTimeout(tick, delay);
    };
    async function tick() {
      try {
        const status = await api.status(meetingId);
        if (!active) return;
        setPoll({ status, error: null });
        const key = `${status.status}/${status.stage}`;
        if (key !== lastKey) { attempt = 0; lastKey = key; }
        if (isActive(status)) schedule();
      } catch (raw) {
        if (!active) return;
        const error = asApiError(raw);
        setPoll((previous) => ({ status: previous.status, error }));
        // A missing meeting will not appear later; transient failures keep retrying.
        if (error.code !== 'meeting_not_found') schedule();
      }
    }
    tick();
    return () => { active = false; clearTimeout(timer); };
  }, [meetingId, generation]);
  const restart = useCallback((next?: ProcessingStatus) => {
    if (next) setPoll({ status: next, error: null });
    setGeneration((k) => k + 1);
  }, []);
  return { ...poll, restart };
}

function useAudioRecord(meetingId: string, status: ProcessingStatus | null): AudioRecord | null {
  const [record, setRecord] = useState<AudioRecord | null>(null);
  // The decoded AudioRecord exists once audio preparation has passed.
  const prepared = status !== null && !['upload', 'audio'].includes(status.stage);
  useEffect(() => {
    setRecord(null);
  }, [meetingId]);
  useEffect(() => {
    if (!prepared || record) return;
    let active = true;
    api.meeting(meetingId).then((detail) => active && setRecord(detail.audio), () => undefined);
    return () => { active = false; };
  }, [meetingId, prepared, record]);
  return record;
}

function RecordingCard({ record }: { record: AudioRecord | null }) {
  return (
    <Card title="Recording" actions={record?.is_demo && <Badge tone="warning">Demo data</Badge>}>
      {record ? (
        <dl className="meta">
          <div><dt>Duration</dt><dd className="mono">{formatTime(record.duration_sec)}</dd></div>
          <div><dt>File</dt><dd>{record.original_filename}</dd></div>
          <div><dt>Format</dt><dd>{record.format.toUpperCase()} · {formatBytes(record.upload_bytes)}</dd></div>
          <div>
            <dt>Source audio</dt>
            <dd>{record.original_sample_rate_hz / 1000} kHz · {record.original_channels === 1 ? 'mono' : 'stereo'}</dd>
          </div>
        </dl>
      ) : (
        <p className="subtle">Details appear once the audio has been prepared.</p>
      )}
    </Card>
  );
}

export default function MeetingPage() {
  const { meetingId = '' } = useParams();
  const { status, error, restart } = useStatusPolling(meetingId);
  const record = useAudioRecord(meetingId, status);
  const transcript = useTranscript(meetingId, status?.transcript_revision ?? null);
  const summary = useSummary(meetingId, status?.summary_status === 'completed' ? status.summary_revision : null);
  const transcriptRevision = status?.transcript_revision ?? null;
  const retrySummary = useCallback(async () => {
    if (transcriptRevision === null) return;
    const accepted = await api.retrySummary(meetingId, transcriptRevision);
    restart(accepted.status);
  }, [meetingId, transcriptRevision, restart]);
  const health = useHealth();

  if (error?.code === 'meeting_not_found') {
    return (
      <FadeIn>
        <Card>
          <EmptyState icon={FileQuestion} title="Meeting not found">
            <Link to="/">Back to meetings</Link>
          </EmptyState>
        </Card>
      </FadeIn>
    );
  }
  if (!status) {
    return error
      ? <Banner tone="danger">{describeError(error.code)}</Banner>
      : <EmptyState icon={FileQuestion} title="Loading meeting"><Spinner /></EmptyState>;
  }

  const waitingForModels = status.status === 'queued' && status.stage === 'vad'
    && health.state === 'ready' && !health.value.processing_ready;

  // Once a transcript exists it takes the main column and processing moves to the side.
  const processing = (
    <Card title="Processing" actions={isActive(status) && <span className="subtle">Updates automatically</span>}>
      <StageList processing={status} />
    </Card>
  );

  return (
    <FadeIn>
      <Link to="/" className="subtle"><ArrowLeft size={14} aria-hidden /> All meetings</Link>
      <PageHeader title={record?.title ?? 'Meeting'} description={<span className="mono">{meetingId}</span>}
                  actions={
                    <span className="card-actions">
                      {/* Single-column layouts put the export card after the whole transcript. */}
                      {status.transcript_revision !== null && (
                        <Button variant="ghost" icon={Download} className="jump-export"
                                onClick={() => document.getElementById('export')?.scrollIntoView?.({ block: 'start' })}>
                          Export
                        </Button>
                      )}
                      <StatusBadge processing={status} />
                    </span>
                  } />
      {error && <Banner tone="warning">{describeError(error.code)} Retrying automatically.</Banner>}
      {status.status === 'failed' && status.error && (
        <Banner tone="danger">{describeError(status.error.code)}</Banner>
      )}
      {waitingForModels && (
        <Banner tone="info">
          The recording is prepared and waiting for speech detection. Processing models are not connected on this server yet.
        </Banner>
      )}
      <div className="layout-2">
        <div className="stack">
          {transcript.load ? (
            <TranscriptPanel load={transcript.load} record={record} onRetry={transcript.reload}
                             summary={{ state: summaryState(status), load: summary.load, onReload: summary.reload,
                                        onRetry: retrySummary }} />
          ) : processing}
        </div>
        <div className="stack">
          {transcript.load && processing}
          <RecordingCard record={record} />
          {status.transcript_revision !== null && (
            <div id="export">
              <ExportCard meetingId={meetingId} transcriptRevision={status.transcript_revision}
                          summaryRevision={summaryState(status) === 'ready' ? status.summary_revision : null}
                          summaryNote={summaryUnavailableNote(summaryState(status))} />
            </div>
          )}
        </div>
      </div>
    </FadeIn>
  );
}
