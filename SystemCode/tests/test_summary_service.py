"""Original transcript fixtures and offline HTTP transport, no credentials/network."""
import json
import threading
import time
import httpx
import pytest
from meettrace_contracts import TranscriptResult, validate_summary
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_backend.summary import GroundedSummaryService, SummaryFailure, ChatCompletion, build_from_env


def context():
    return Context(threading.Event(), time.monotonic() + 120)


def transcript(texts=None, review=False):
    texts = texts if texts is not None else ['Alice will send the draft by Friday.']
    return TranscriptResult(meeting_id='m', duration_sec=float(max(1, len(texts))), model_version='synthetic-test',
        transcript_revision=2, speakers=[{'speaker_id':'s', 'label':'Speaker 1'}],
        segments=[dict(segment_id=f'seg{i}', text=t, speaker_id='s', start_sec=float(i), end_sec=float(i+1),
                       alignment_status='aligned', needs_review=review) for i,t in enumerate(texts)])


def item(sid='seg0', quote='Alice will send the draft by Friday.', **changes):
    return dict(text='Send the draft.', source_segment_ids=[sid], evidence=[dict(segment_id=sid, quote=quote)],
                owner='Alice', due_date='Friday', **changes)


def output(value=None):
    return json.dumps(dict(key_points=[], decisions=[], action_items=[value or item()]))


class Completion:
    identity = 'synthetic-offline-provider'
    def __init__(self, function=None):
        self.calls=[]; self.function=function or (lambda _: output())
    def __call__(self, messages, ctx):
        self.calls.append(messages)
        return self.function(json.loads(messages[1]['content']))


def test_current_version_server_ids_and_evidence_removed():
    completion=Completion(); service=GroundedSummaryService(completion)
    t=transcript(); original=t.model_dump_json()
    result=service(t, 3, context())
    validate_summary(t,result)
    assert result.transcript_revision==2 and result.summary_revision==3
    assert result.model_version==service.version
    assert result.action_items[0].item_id=='sum-r3-1'
    assert result.action_items[0].owner=='Alice'
    assert 'evidence' not in result.action_items[0].model_dump()
    assert t.model_dump_json()==original


def test_empty_transcript_no_provider_call_and_uncertain_owner_null():
    completion=Completion(); service=GroundedSummaryService(completion)
    assert not service(transcript([]), 1, context()).action_items
    assert not completion.calls
    assert service(transcript(review=True),1,context()).action_items[0].owner is None


@pytest.mark.parametrize('change', ['missing_ref','other_chunk','quote','owner','due','duplicate_ref','duplicate_evidence','extra','version','invalid_json','duplicate_key','length'])
def test_reject_unsupported_or_invalid_outputs(change):
    i=item(); value=dict(key_points=[],decisions=[],action_items=[i])
    if change=='missing_ref': i['source_segment_ids']=[]
    if change=='other_chunk': i['source_segment_ids']=['seg9']; i['evidence'][0]['segment_id']='seg9'
    if change=='quote': i['evidence'][0]['quote']='fabricated SECRET'
    if change=='owner': i['owner']='Bob'
    if change=='due': i['due_date']='Monday'
    if change=='duplicate_ref': i['source_segment_ids']*=2
    if change=='duplicate_evidence': i['evidence']*=2
    if change=='extra': i['timestamp']=42
    if change=='version': value['transcript_revision']=1
    raw=json.dumps(value)
    if change=='invalid_json': raw='not JSON SECRET'
    if change=='duplicate_key': raw='{"key_points":[],"key_points":[],"decisions":[],"action_items":[]}'
    if change=='length': raw='x'*256001
    with pytest.raises(SummaryFailure) as exc:
        GroundedSummaryService(Completion(lambda _:raw))(transcript(),1,context())
    assert 'SECRET' not in str(exc.value)


def test_chunk_tail_preserved_dedup_sources_and_owner_conflict():
    texts=[t + ' Additional meeting context.' * 3 for t in ['Alice will send the draft by Friday.','Bob will send the draft by Monday.','Last topic is retained.']]
    def respond(data):
        s=data['segments'][0]; sid=s['segment_id']; quote=s['text']
        if sid=='seg2':
            return json.dumps(dict(key_points=[dict(text='Tail topic.',source_segment_ids=[sid],evidence=[dict(segment_id=sid,quote=quote)],owner=None,due_date=None)],decisions=[],action_items=[]))
        v=item(sid,quote);v['owner']='Alice' if sid=='seg0' else 'Bob';v['due_date']='Friday' if sid=='seg0' else 'Monday'
        return output(v)
    completion=Completion(respond)
    # 512 bytes fits one segment but not two with these payloads.
    result=GroundedSummaryService(completion,chunk_bytes=512)(transcript(texts),1,context())
    assert len(completion.calls)==3
    assert result.action_items[0].source_segment_ids==['seg0','seg1']
    assert result.action_items[0].owner is None and result.action_items[0].due_date is None
    assert result.key_points[0].source_segment_ids==['seg2']


def test_preflight_budget_before_any_call():
    c=Completion(); s=GroundedSummaryService(c,chunk_bytes=512,max_chunks=1)
    with pytest.raises(SummaryFailure): s(transcript(['x'*400,'y'*400]),1,context())
    assert not c.calls
    with pytest.raises(SummaryFailure): s(transcript(['x'*1000]),1,context())
    assert not c.calls


def test_cancel_before_call_and_after_response():
    c=Completion();s=GroundedSummaryService(c);ctx=context();ctx.stop.set()
    with pytest.raises(Cancelled):s(transcript(),1,ctx)
    assert not c.calls
    ctx=context()
    def respond(_):ctx.stop.set();return output()
    with pytest.raises(Cancelled):GroundedSummaryService(Completion(respond))(transcript(),1,ctx)


def provider(handler, **kwargs):
    return ChatCompletion(endpoint='https://example.invalid/v1/chat/completions',model='configured-test-model',
                          api_key='not-a-real-secret',transport=httpx.MockTransport(handler),**kwargs)


def envelope(content=None, finish='stop'):
    return {'choices':[{'finish_reason':finish,'message':{'content':content or output()}}]}


def test_http_adapter_request_and_success():
    def handler(request):
        body=json.loads(request.content)
        assert body['response_format']=={'type':'json_object'}
        assert body['max_completion_tokens']==2500
        assert request.headers['Authorization']=='Bearer not-a-real-secret'
        return httpx.Response(200,json=envelope())
    result=GroundedSummaryService(provider(handler))(transcript(),1,context())
    assert result.action_items[0].owner=='Alice'


@pytest.mark.parametrize('status', [400,401,403,302])
def test_provider_rejection_no_retry_and_no_leaked_body(status):
    calls=[]
    def handler(request):calls.append(request);return httpx.Response(status,text='SECRET provider details')
    with pytest.raises(SummaryFailure) as exc:provider(handler)([],context())
    assert len(calls)==1 and 'SECRET' not in str(exc.value)


def test_transient_retry_bound():
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(503) if len(calls)==1 else httpx.Response(200,json=envelope())
    assert provider(handler)([],context())==output()
    assert len(calls)==2
    calls.clear()
    def fail(request):calls.append(request);raise httpx.ReadTimeout('SECRET')
    with pytest.raises(SummaryFailure):provider(fail)([],context())
    assert len(calls)==2


@pytest.mark.parametrize('data', [envelope(finish='length'), {'choices':[]}, {'choices':[{'finish_reason':'stop','message':{'content':None,'refusal':'no'}}]}, {}])
def test_incomplete_and_malformed_provider_output(data):
    with pytest.raises(SummaryFailure):provider(lambda _:httpx.Response(200,json=data))([],context())


def test_response_size_and_missing_configuration(monkeypatch):
    with pytest.raises(SummaryFailure):provider(lambda _:httpx.Response(200,content=b'x'*256001))([],context())
    for key in ['MEETTRACE_SUMMARY_ENDPOINT','MEETTRACE_SUMMARY_MODEL','MEETTRACE_SUMMARY_API_KEY']:
        monkeypatch.delenv(key,raising=False)
    with pytest.raises(ValueError):build_from_env()


def test_version_changes_with_model_and_chunk_policy():
    a=GroundedSummaryService(Completion())
    b=GroundedSummaryService(Completion(),chunk_bytes=512)
    assert a.version != b.version


def test_reference_to_another_existing_chunk_is_rejected():
    texts=['Alice will send the draft by Friday.'+' context'*20]*2
    # seg1 exists in the transcript, but was not provided in the first chunk.
    c=Completion(lambda _:output(item('seg1',texts[1])))
    with pytest.raises(SummaryFailure):
        GroundedSummaryService(c,chunk_bytes=512)(transcript(texts),1,context())
    assert len(c.calls)==1


def test_later_chunk_failure_does_not_return_partial_summary():
    texts=['Alice will send the draft by Friday.'+' context'*20]*2
    c=Completion(lambda data: output(item('seg0',texts[0])) if data['segments'][0]['segment_id']=='seg0' else 'bad')
    with pytest.raises(SummaryFailure):
        GroundedSummaryService(c,chunk_bytes=512)(transcript(texts),1,context())
    assert len(c.calls)==2
