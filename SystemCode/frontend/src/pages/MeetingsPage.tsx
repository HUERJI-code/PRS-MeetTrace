import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, api, describeError } from '../api/client';
import type { HealthResponse, MeetingListResponse } from '../api/contracts';
import StatusBadge from '../components/StatusBadge';
import { statusDetail } from '../status';

export const PAGE_SIZE = 20;

type Load<T> = { state: 'loading' } | { state: 'ready'; value: T } | { state: 'error'; error: ApiError };

function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError('invalid_response', describeError('invalid_response'), null);
}

function HealthBanner({ health }: { health: Load<HealthResponse> }) {
  if (health.state === 'loading') return null;
  if (health.state === 'error') {
    return <p className="banner banner-error" role="alert">{describeError(health.error.code)}</p>;
  }
  if (health.value.processing_ready) return null;
  return (
    <p className="banner banner-warning" role="status">
      Speech processing is not connected on this server yet. Uploaded recordings are decoded and then wait in the queue.
    </p>
  );
}

export default function MeetingsPage() {
  const [offset, setOffset] = useState(0);
  const [list, setList] = useState<Load<MeetingListResponse>>({ state: 'loading' });
  const [health, setHealth] = useState<Load<HealthResponse>>({ state: 'loading' });

  useEffect(() => {
    let active = true;
    api.health().then(
      (value) => active && setHealth({ state: 'ready', value }),
      (error: unknown) => active && setHealth({ state: 'error', error: asApiError(error) }),
    );
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setList({ state: 'loading' });
    api.listMeetings(offset, PAGE_SIZE).then(
      (value) => active && setList({ state: 'ready', value }),
      (error: unknown) => active && setList({ state: 'error', error: asApiError(error) }),
    );
    return () => { active = false; };
  }, [offset]);

  return (
    <section>
      <h1>Meetings</h1>
      <HealthBanner health={health} />
      {list.state === 'loading' && <p className="muted">Loading meetings…</p>}
      {list.state === 'error' && <p className="banner banner-error" role="alert">{describeError(list.error.code)}</p>}
      {list.state === 'ready' && list.value.items.length === 0 && (
        <p className="muted">No meetings yet. Upload a recording to get started.</p>
      )}
      {list.state === 'ready' && list.value.items.length > 0 && (
        <>
          <ul className="meeting-list">
            {list.value.items.map((item) => (
              <li key={item.meeting_id}>
                <Link to={`/meetings/${encodeURIComponent(item.meeting_id)}`}>{item.title}</Link>
                <StatusBadge processing={item.processing} />
                <span className="muted">{statusDetail(item.processing)}</span>
              </li>
            ))}
          </ul>
          <nav className="pager" aria-label="Meeting pages">
            <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              Previous
            </button>
            <span>
              {list.value.offset + 1}–{list.value.offset + list.value.items.length} of {list.value.total}
            </span>
            <button type="button" disabled={offset + PAGE_SIZE >= list.value.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}>
              Next
            </button>
          </nav>
        </>
      )}
    </section>
  );
}
