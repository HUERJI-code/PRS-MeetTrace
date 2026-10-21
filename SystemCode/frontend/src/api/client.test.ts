import { describe, expect, it, vi } from 'vitest';
import { ApiError, api, describeError } from './client';

function respond(status: number, body: unknown, headers: Record<string, string> = {}) {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return vi.fn<typeof fetch>(async () => new Response(text, { status, headers }));
}

describe('api client', () => {
  it('requests the v1 prefix and returns parsed JSON', async () => {
    const fetchMock = respond(200, { items: [], total: 0, offset: 20, limit: 10 });
    vi.stubGlobal('fetch', fetchMock);
    const result = await api.listMeetings(20, 10);
    expect(result.total).toBe(0);
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/v1/meetings?offset=20&limit=10');
  });

  it('encodes meeting ids in paths', async () => {
    const fetchMock = respond(200, {});
    vi.stubGlobal('fetch', fetchMock);
    await api.status('a/b');
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/v1/meetings/a%2Fb/status');
  });

  it('sends export revisions explicitly and omits a missing summary revision', async () => {
    const fetchMock = respond(200, {});
    vi.stubGlobal('fetch', fetchMock);
    await api.exportMeeting('m1', { format: 'txt', transcript_revision: 2, summary_revision: 1 });
    await api.exportMeeting('m1', { format: 'json', transcript_revision: 2, summary_revision: null });
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      '/api/v1/meetings/m1/export?format=txt&transcript_revision=2&summary_revision=1',
      '/api/v1/meetings/m1/export?format=json&transcript_revision=2',
    ]);
  });

  it('maps ErrorResponse bodies to ApiError with code and request id', async () => {
    vi.stubGlobal('fetch', respond(404, {
      code: 'meeting_not_found', message: 'Meeting not found.', details: null, request_id: 'req_1',
    }));
    const error = await api.meeting('missing').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: 'meeting_not_found', status: 404, requestId: 'req_1' });
    expect(describeError((error as ApiError).code)).toBe('This meeting does not exist.');
  });

  it('falls back to the response header request id and internal_error for unknown bodies', async () => {
    vi.stubGlobal('fetch', respond(500, '<html>oops</html>', { 'X-Request-ID': 'req_header' }));
    await expect(api.health()).rejects.toMatchObject({ code: 'internal_error', status: 500, requestId: 'req_header' });
    vi.stubGlobal('fetch', respond(502, { code: 'something_new', message: 'x' }));
    await expect(api.health()).rejects.toMatchObject({ code: 'internal_error', status: 502 });
  });

  it('reports network failures and non-JSON success bodies distinctly', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(api.health()).rejects.toMatchObject({ code: 'network_error', status: null });
    vi.stubGlobal('fetch', respond(200, 'not json'));
    await expect(api.health()).rejects.toMatchObject({ code: 'invalid_response', status: 200 });
  });

  it('uploads multipart via XHR with a trimmed title and measured progress', async () => {
    const sent: FakeXhr[] = [];
    class FakeXhr {
      method = ''; url = ''; status = 0; responseText = ''; body: FormData | null = null;
      upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      open(method: string, url: string) { this.method = method; this.url = url; }
      setRequestHeader() {}
      getResponseHeader() { return 'req_up'; }
      send(body: FormData) {
        this.body = body;
        sent.push(this);
        this.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 } as ProgressEvent);
        this.status = 202;
        this.responseText = JSON.stringify({ meeting_id: 'm1' });
        this.onload?.();
      }
    }
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    const progress: number[] = [];
    const accepted = await api.upload(new File(['abc'], 'talk.wav'), '  Weekly sync  ', (f) => progress.push(f));
    expect(accepted.meeting_id).toBe('m1');
    expect(progress).toEqual([0.5]);
    expect(sent[0]).toMatchObject({ method: 'POST', url: '/api/v1/meetings' });
    expect((sent[0]!.body!.get('file') as File).name).toBe('talk.wav');
    expect(sent[0]!.body!.get('title')).toBe('Weekly sync');
    await api.upload(new File(['abc'], 'talk.wav'), '   ');
    expect(sent[1]!.body!.has('title')).toBe(false);
  });

  it('maps XHR upload errors like other requests', async () => {
    class RejectingXhr {
      status = 413; responseText = JSON.stringify({ code: 'upload_too_large', message: 'Too large.', request_id: 'req_big' });
      upload = { onprogress: null }; onload: (() => void) | null = null; onerror: (() => void) | null = null;
      open() {} setRequestHeader() {} getResponseHeader() { return null; }
      send() { this.onload?.(); }
    }
    vi.stubGlobal('XMLHttpRequest', RejectingXhr);
    await expect(api.upload(new File(['a'], 'a.wav'))).rejects.toMatchObject({ code: 'upload_too_large', requestId: 'req_big' });
    class OfflineXhr extends RejectingXhr { send() { this.onerror?.(); } }
    vi.stubGlobal('XMLHttpRequest', OfflineXhr);
    await expect(api.upload(new File(['a'], 'a.wav'))).rejects.toMatchObject({ code: 'network_error' });
  });
});
