import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight, Inbox } from 'lucide-react';
import { api, describeError } from '../api/client';
import type { MeetingListResponse } from '../api/contracts';
import StatusBadge from '../components/StatusBadge';
import UploadCard from '../components/UploadCard';
import { asApiError, useHealth, type Load } from '../hooks';
import { statusDetail } from '../status';
import { Banner, Button, Card, EmptyState, FadeIn, PageHeader, Spinner } from '../ui';

export const PAGE_SIZE = 20;

export default function MeetingsPage() {
  const health = useHealth();
  const [offset, setOffset] = useState(0);
  const [list, setList] = useState<Load<MeetingListResponse>>({ state: 'loading' });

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
    <FadeIn>
      <PageHeader title="Meetings"
                  description="Upload English meeting recordings and review speaker-attributed transcripts." />
      {health.state === 'error' && <Banner tone="danger">{describeError(health.error.code)}</Banner>}
      {health.state === 'ready' && !health.value.processing_ready && (
        <Banner tone="warning">
          Speech processing is not connected on this server yet. Uploaded recordings are decoded and then wait in the queue.
        </Banner>
      )}
      <div className="stack">
        <UploadCard />
        <Card title="Recent meetings" flush>
          {list.state === 'loading' && <EmptyState icon={Inbox} title="Loading meetings"><Spinner /></EmptyState>}
          {list.state === 'error' && <div className="empty"><Banner tone="danger">{describeError(list.error.code)}</Banner></div>}
          {list.state === 'ready' && list.value.items.length === 0 && (
            <EmptyState icon={Inbox} title="No meetings yet">Upload a recording above to get started.</EmptyState>
          )}
          {list.state === 'ready' && list.value.items.length > 0 && (
            <>
              <ul className="meeting-list" aria-label="Meetings">
                {list.value.items.map((item) => (
                  <li key={item.meeting_id}>
                    <Link className="meeting-row" to={`/meetings/${encodeURIComponent(item.meeting_id)}`}>
                      <span className="title">{item.title}</span>
                      <StatusBadge processing={item.processing} />
                      <span className="detail">{statusDetail(item.processing)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
              <nav className="pager" aria-label="Meeting pages">
                <Button variant="ghost" icon={ChevronLeft} disabled={offset === 0}
                        onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
                <span className="subtle mono">
                  {list.value.offset + 1}–{list.value.offset + list.value.items.length} of {list.value.total}
                </span>
                <Button variant="ghost" disabled={offset + PAGE_SIZE >= list.value.total}
                        onClick={() => setOffset(offset + PAGE_SIZE)}>
                  Next <ChevronRight size={16} aria-hidden />
                </Button>
              </nav>
            </>
          )}
        </Card>
      </div>
    </FadeIn>
  );
}
