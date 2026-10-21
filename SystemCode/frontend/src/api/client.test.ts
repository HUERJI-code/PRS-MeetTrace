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

  it('uploads multipart with a trimmed optional title', async () => {
    const fetchMock = respond(202, { meeting_id: 'm1' });
    vi.stubGlobal('fetch', fetchMock);
    await api.upload(new File(['abc'], 'talk.wav', { type: 'audio/wav' }), '  Weekly sync  ');
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.method).toBe('POST');
    const form = init.body as FormData;
    expect((form.get('file') as File).name).toBe('talk.wav');
    expect(form.get('title')).toBe('Weekly sync');
    await api.upload(new File(['abc'], 'talk.wav'), '   ');
    expect((fetchMock.mock.calls[1]?.[1] as RequestInit & { body: FormData }).body.has('title')).toBe(false);
  });
});
