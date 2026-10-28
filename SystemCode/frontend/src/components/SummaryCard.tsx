import { useState } from 'react';
import { ClipboardList, RotateCw, Sparkles } from 'lucide-react';
import { describeError } from '../api/client';
import type { ActionItem, Segment, SummaryItem, SummaryResult } from '../api/contracts';
import { asApiError, type Load } from '../hooks';
import { retryErrorMessage, isMockVersion, type SummaryState } from '../summary';
import { isReliable, playbackTargets, type TimedSegment } from '../transcript';
import { Badge, Banner, Button, Card, EmptyState, Spinner } from '../ui';

export type SummaryProps = {
  state: SummaryState;
  load: Load<SummaryResult> | null;
  onReload: () => void;
  /** Starts a summary-only retry for the current transcript revision; rejects with an ApiError. */
  onRetry: () => Promise<void>;
};

function Items({ title, items, segments, targets, playbackAvailable, onSource }: {
  title: string; items: Array<SummaryItem | ActionItem>; segments: Map<string, Segment>;
  targets: ReadonlyMap<string, TimedSegment>; playbackAvailable: boolean; onSource: (segmentId: string) => void;
}) {
  if (items.length === 0) return null;
  return (
    <section className="summary-section">
      <h3>{title}</h3>
      <ul className="summary-list">
        {items.map((item) => {
          const action = 'owner' in item ? item : null;
          // Resolve all citations in this revision; citation order does not determine playback.
          const target = item.source_segment_ids.map((id) => segments.get(id))
            .filter((segment): segment is Segment => segment !== undefined)
            .filter((segment) => targets.has(segment.segment_id))
            .sort((a, b) => targets.get(a.segment_id)!.start_sec - targets.get(b.segment_id)!.start_sec)[0];
          const unavailable = !playbackAvailable ? 'Recording unavailable.'
            : !target ? 'No timed source available.' : null;
          const hintId = 'summary-source-' + item.item_id;
          return (
            <li key={item.item_id}>
              <p><button type="button" className="summary-text" disabled={!!unavailable}
                         aria-describedby={unavailable ? hintId : undefined}
                         title={unavailable ?? (target && !isReliable(target)
                           ? 'Approximate playback starts at the previous passage; the cited words have no reliable timing.'
                           : 'Play cited recording')}
                         onClick={() => target && onSource(target.segment_id)}>{item.text}</button></p>
              {unavailable && <p className="subtle" id={hintId}>{unavailable}</p>}
              {action && (action.owner || action.due_date) && (
                <p className="subtle">
                  {[action.owner && `Owner: ${action.owner}`, action.due_date && `Due: ${action.due_date}`]
                    .filter(Boolean).join(' · ')}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function RetryBanner({ tone, message, action, onRetry }:
  { tone: 'warning' | 'info'; message: string; action: string; onRetry: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const retry = async () => {
    setBusy(true);
    setError(null);
    try {
      await onRetry();
    } catch (raw) {
      setError(retryErrorMessage(asApiError(raw)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack">
      <Banner tone={tone}>{message}</Banner>
      <div><Button icon={RotateCw} disabled={busy} onClick={retry}>{busy ? 'Starting…' : action}</Button></div>
      {error && <Banner tone="danger">{error}</Banner>}
    </div>
  );
}

/**
 * Key points, decisions and action items. Every item links to the transcript segments it cites;
 * the summary has no times of its own, so playback times come from the transcript.
 */
export default function SummaryCard({ summary, transcriptRevision, segments, targets = playbackTargets([...segments.values()]), playbackAvailable, onSource }: {
  summary: SummaryProps; transcriptRevision: number; segments: Map<string, Segment>;
  targets?: ReadonlyMap<string, TimedSegment>;
  playbackAvailable: boolean; onSource: (segmentId: string) => void;
}) {
  const { state, load } = summary;
  const value = state === 'ready' && load?.state === 'ready' ? load.value : null;
  // A summary bound to another transcript revision cannot resolve its citations here.
  const stale = state === 'stale' || (value !== null && value.transcript_revision !== transcriptRevision);
  const actions = value && !stale && (
    <span className="card-actions">
      {isMockVersion(value.model_version) && <Badge tone="warning">Mock summary</Badge>}
      <span className="subtle">Revision {value.summary_revision}</span>
    </span>
  );

  let body;
  if (stale) {
    body = <RetryBanner tone="info" action="Regenerate summary" onRetry={summary.onRetry}
                        message="The transcript changed after this summary was written." />;
  } else if (state === 'failed') {
    body = <RetryBanner tone="warning" action="Retry summary" onRetry={summary.onRetry}
                        message="The summary could not be generated. The transcript is still available." />;
  } else if (state === 'waiting' || state === 'running') {
    body = (
      <EmptyState icon={Sparkles} title={state === 'running' ? 'Writing the summary' : 'Summary not ready yet'}>
        {state === 'running' ? <Spinner label="Generating" /> : 'It is generated after the transcript.'}
      </EmptyState>
    );
  } else if (!load || load.state === 'loading') {
    body = <EmptyState icon={Sparkles} title="Loading summary"><Spinner /></EmptyState>;
  } else if (load.state === 'error') {
    body = (
      <div className="stack">
        <Banner tone="danger">{describeError(load.error.code)}</Banner>
        <div><Button icon={RotateCw} onClick={summary.onReload}>Try again</Button></div>
      </div>
    );
  } else if (value!.key_points.length + value!.decisions.length + value!.action_items.length === 0) {
    body = <EmptyState icon={ClipboardList} title="Nothing to summarize">No key points, decisions or action items were found.</EmptyState>;
  } else {
    const common = { segments, targets, playbackAvailable, onSource };
    body = (
      <>
        <Items title="Key points" items={value!.key_points} {...common} />
        <Items title="Decisions" items={value!.decisions} {...common} />
        <Items title="Action items" items={value!.action_items} {...common} />
      </>
    );
  }

  return <Card title="Summary" actions={actions}>{body}</Card>;
}
