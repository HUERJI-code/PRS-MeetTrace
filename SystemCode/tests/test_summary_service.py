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


def item(sid='seg0', **changes):
    value = dict(text='Send the draft.', source_segment_ids=[sid], owner='Alice', due_date='Friday')
    value.update(changes)
    return value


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


@pytest.mark.parametrize('change', ['missing_ref','other_chunk','owner','due','duplicate_ref','unexpected_evidence','extra','version','invalid_json','duplicate_key','length','missing_field','wrong_type'])
def test_reject_unsupported_or_invalid_outputs(change):
    i=item(); value=dict(key_points=[],decisions=[],action_items=[i])
    if change=='missing_ref': i['source_segment_ids']=[]
    if change=='other_chunk': i['source_segment_ids']=['seg9']
    if change=='owner': i['owner']='Bob'
    if change=='due': i['due_date']='Monday'
    if change=='duplicate_ref': i['source_segment_ids']*=2
    if change=='unexpected_evidence': i['evidence']=[dict(segment_id='seg0',quote='SECRET old protocol')]
    if change=='extra': i['timestamp']=42
    if change=='version': value['transcript_revision']=1
    if change=='missing_field': i.pop('owner')
    if change=='wrong_type': i['source_segment_ids']='SECRET not a list'
    raw=json.dumps(value)
    if change=='invalid_json': raw='not JSON SECRET'
    if change=='duplicate_key': raw='{"key_points":[],"key_points":[],"decisions":[],"action_items":[]}'
    if change=='length': raw='x'*256001
    with pytest.raises(SummaryFailure) as exc:
        GroundedSummaryService(Completion(lambda _:raw))(transcript(),1,context())
    assert 'SECRET' not in str(exc.value)
    group = ('refs' if change in {'other_chunk', 'duplicate_ref'} else
             'fields' if change in {'owner', 'due'} else
             'shape_too_short' if change == 'missing_ref' else
             'shape_extra' if change in {'extra', 'version', 'unexpected_evidence'} else
             'shape_missing' if change == 'missing_field' else
             'shape_schema' if change == 'wrong_type' else
             'shape_json' if change in {'invalid_json', 'duplicate_key'} else 'shape')
    assert str(exc.value) == 'summary_output_invalid_' + group



def test_chunk_tail_preserved_dedup_sources_and_owner_conflict():
    texts=[t + ' Additional meeting context.' * 3 for t in ['Alice will send the draft by Friday.','Bob will send the draft by Monday.','Last topic is retained.']]
    def respond(data):
        s=data['segments'][0]; sid=s['segment_id']
        if sid=='seg2':
            return json.dumps(dict(key_points=[dict(text='Tail topic.',source_segment_ids=[sid],owner=None,due_date=None)],decisions=[],action_items=[]))
        v=item(sid);v['owner']='Alice' if sid=='seg0' else 'Bob';v['due_date']='Friday' if sid=='seg0' else 'Monday'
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


def test_optional_reasoning_effort_preserves_legacy_identity_and_payload():
    import hashlib
    endpoint = 'https://example.invalid/v1/chat/completions'
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=envelope())
    default = ChatCompletion(endpoint=endpoint, model='configured-test-model', api_key='not-a-real-secret',
                             transport=httpx.MockTransport(handler))
    legacy_identity = hashlib.sha256(json.dumps([endpoint, 'configured-test-model', 2, 2500]).encode()).hexdigest()
    assert default.identity == legacy_identity
    default([], context())
    assert 'reasoning_effort' not in seen[-1]
    explicit = ChatCompletion(endpoint=endpoint, model='configured-test-model', api_key='not-a-real-secret',
                              reasoning_effort='none', transport=httpx.MockTransport(handler))
    assert explicit.identity != legacy_identity
    explicit([], context())
    assert seen[-1]['reasoning_effort'] == 'none'


def test_reference_to_another_existing_chunk_is_rejected():
    texts=['Alice will send the draft by Friday.'+' context'*20+'.']*2
    # seg1 exists in the transcript, but was not provided in the first chunk.
    c=Completion(lambda _:output(item('seg1')))
    with pytest.raises(SummaryFailure):
        GroundedSummaryService(c,chunk_bytes=512)(transcript(texts),1,context())
    assert len(c.calls)==1


def test_later_chunk_failure_does_not_return_partial_summary():
    texts=['Alice will send the draft by Friday.'+' context'*20+'.']*2
    c=Completion(lambda data: output(item('seg0')) if data['segments'][0]['segment_id']=='seg0' else 'bad')
    with pytest.raises(SummaryFailure):
        GroundedSummaryService(c,chunk_bytes=512)(transcript(texts),1,context())
    assert len(c.calls)==2


def test_fragmented_condition_negation_and_object_expand_to_original_sources():
    # Original equivalent of the failure: permission, scope, negation and object
    # are spread across fragments; citations must retain all of them.
    texts = ['During solo work', 'you may reposition', 'the screens',
             'during reviews', 'use the guides so you do not', 'obscure',
             'the wall display.', 'Unrelated budget discussion.']
    t = transcript(texts)
    t.segments[4].needs_review = True
    def respond(data):
        u = data['segments'][0]
        assert u['text'] == ' '.join(texts[:7])
        return output(dict(text='During solo work screens may move; review guides keep the display visible.',
                           source_segment_ids=[u['segment_id']],
                           owner=None, due_date=None))
    result = GroundedSummaryService(Completion(respond))(t, 1, context())
    assert result.action_items[0].source_segment_ids == [f'seg{i}' for i in range(7)]
    assert 'seg7' not in result.action_items[0].source_segment_ids
    assert result.action_items[0].owner is None


def test_server_evidence_expands_condition_negation_and_object():
    t = transcript(['If approved', 'Alice will not', 'send the draft by Friday.'])
    c = Completion(lambda _: output(dict(text='Draft condition.', source_segment_ids=['seg0'],
        owner=None, due_date=None)))
    result = GroundedSummaryService(c)(t, 1, context())
    assert result.action_items[0].source_segment_ids == ['seg0', 'seg1', 'seg2']


def test_unit_preflight_rejects_oversized_units_before_any_call():
    for texts, budget in [(['context' * 30, 'more' * 30], 512),
                          (['x' * 13000], 12000)]:
        c = Completion()
        with pytest.raises(SummaryFailure):
            GroundedSummaryService(c, chunk_bytes=budget)(transcript(texts), 1, context())
        assert not c.calls


def test_long_unpunctuated_speech_uses_bounded_overlapping_windows_without_quote_output():
    from meettrace_backend.summary.service import context_units
    t = transcript([f'fragment {i} continued' for i in range(100)])
    units = context_units(t)
    assert len({u['segment_id'] for u in units}) == len(units)
    assert set(sid for u in units for sid in u['source_segment_ids']) == {f'seg{i}' for i in range(100)}
    assert all(len(u['source_segment_ids']) <= 24 and len(u['text']) <= 2000 for u in units)
    assert all(u['context_incomplete'] for u in units)
    for left, right in zip(units, units[1:]):
        assert left['source_segment_ids'][-6:] == right['source_segment_ids'][:6]
        assert right['segment_id'] in left['context_neighbors']
    def respond(data):
        return json.dumps(dict(key_points=[dict(text=u['segment_id'], source_segment_ids=[u['segment_id']],
            owner=None, due_date=None)
            for u in data['segments']], decisions=[], action_items=[]))
    result = GroundedSummaryService(Completion(respond))(t, 1, context())
    assert [i.source_segment_ids for i in result.key_points] == [u['source_segment_ids'] for u in units]


def test_overlap_never_crosses_natural_speaker_or_sentence_boundaries():
    from meettrace_backend.summary.service import context_units
    from meettrace_contracts import Speaker
    t = transcript(['continued'] * 26 + ['Finished.'] + ['new speaker'] * 26)
    t.speakers.append(Speaker(speaker_id='other', label='Speaker 2'))
    for segment in t.segments[27:]:
        segment.speaker_id = 'other'
    units = context_units(t)
    for u in units:
        positions = [int(sid[3:]) for sid in u['source_segment_ids']]
        assert max(positions) < 27 or min(positions) >= 27
        assert all((int(sid[3:]) < 27) == (positions[0] < 27) for sid in u['context_neighbors'])


def test_speaker_switch_and_unknown_context_preserve_original_ids_and_owner_guard():
    from meettrace_backend.summary.service import context_units
    t = transcript(['Alice will', 'send the draft by Friday', 'unless approval is withheld',
                    'I disagree.'])
    # An unknown fragment is included, without assigning its text to Alice.
    t.segments[2].needs_review = True
    t.segments[2].speaker_id = None
    from meettrace_contracts import Speaker
    t.speakers.append(Speaker(speaker_id='other', label='Speaker 2'))
    t.segments[3].speaker_id = 'other'
    units = context_units(t)
    assert [u['source_segment_ids'] for u in units] == [['seg0', 'seg1', 'seg2'], ['seg3']]
    assert units[0]['start_sec'] is None and units[0]['needs_review']
    c = Completion(lambda _: output(item('seg0')))
    assert GroundedSummaryService(c)(t, 1, context()).action_items[0].owner is None


def test_known_time_span_falls_back_to_progressing_single_fragment_windows():
    from meettrace_backend.summary.service import context_units
    t = transcript(['continued', 'unfinished'])
    t.duration_sec = 50
    t.segments[1].end_sec = 41
    t.segments[1].start_sec = 40
    units = context_units(t)
    assert [u['source_segment_ids'] for u in units] == [['seg0'], ['seg1']]
    assert all(u['context_incomplete'] for u in units)
    # Robust even when this internal helper is handed anomalous ordering.
    t.segments.reverse()
    assert len(context_units(t)) == 2


def test_single_valid_long_duration_segment_preserves_text_without_new_rejection():
    from meettrace_backend.summary.service import context_units
    t = transcript()
    t.duration_sec = 45
    t.segments[0].end_sec = 45
    units = context_units(t)
    assert len(units) == 1 and units[0]['text'] == t.segments[0].text
    assert units[0]['context_incomplete'] and not units[0]['context_neighbors']
    result = GroundedSummaryService(Completion())(t, 1, context())
    assert result.action_items[0].source_segment_ids == ['seg0']


def test_large_next_fragment_drops_overlap_instead_of_emitting_duplicate_only_windows():
    from meettrace_backend.summary.service import context_units
    t = transcript(['small fragment'] * 24 + ['x' * 1950, 'ending.'])
    units = context_units(t)
    covered = set()
    for unit in units:
        ids = set(unit['source_segment_ids'])
        assert ids - covered
        covered.update(ids)
    assert covered == {f'seg{i}' for i in range(26)}


@pytest.mark.parametrize('quote', ['original text', 'x' * 2001])
def test_old_evidence_output_is_explicitly_rejected_by_new_private_protocol(quote):
    value = item(evidence=[dict(segment_id='seg0',quote=quote)])
    with pytest.raises(SummaryFailure,match='^summary_output_invalid_shape_extra$'):
        GroundedSummaryService(Completion(lambda _:output(value)))(transcript(),1,context())


def test_metadata_requires_exact_original_text_without_model_quotes():
    # Metadata beyond any short excerpt is still available through server evidence.
    text = 'Context ' * 100 + ' Alice will send the draft by Friday.'
    assert GroundedSummaryService(Completion())(transcript([text]),1,context()).action_items[0].owner == 'Alice'
    for changes in ({'owner': 'ALICE'}, {'owner': 'Bob'}, {'due_date': 'Monday'}):
        with pytest.raises(SummaryFailure,match='summary_output_invalid_fields'):
            GroundedSummaryService(Completion(lambda _:output(item(**changes))))(transcript([text]),1,context())


def test_single_valid_large_text_segment_preserved_under_original_byte_budget():
    from meettrace_backend.summary.service import context_units
    t = transcript(['x' * 4000])
    units = context_units(t)
    assert units[0]['text'] == t.segments[0].text and units[0]['context_incomplete']
    value = dict(text='Content.',source_segment_ids=['seg0'],
                 owner=None,due_date=None)
    result = GroundedSummaryService(Completion(lambda _:output(value)))(t,1,context())
    assert result.action_items[0].source_segment_ids == ['seg0']


def test_provider_sees_unit_ids_without_server_original_fragment_mapping():
    t = transcript(['If approved', 'do not', 'block the display.'])
    def respond(data):
        assert len(data['segments']) == 1
        unit = data['segments'][0]
        assert 'source_segment_ids' not in unit
        assert unit['segment_id'] == 'seg0'
        assert 'seg1' not in json.dumps(data) and 'seg2' not in json.dumps(data)
        return output(dict(text='Keep the display visible if approved.',source_segment_ids=['seg0'],
            owner=None,due_date=None))
    result = GroundedSummaryService(Completion(respond))(t,1,context())
    assert result.action_items[0].source_segment_ids == ['seg0', 'seg1', 'seg2']


def test_shape_diagnostic_never_exposes_arbitrary_extra_key_or_value():
    value = item()
    value['SECRET arbitrary field'] = 'SECRET provider material'
    c = Completion(lambda _: output(value))
    with pytest.raises(SummaryFailure) as error:
        GroundedSummaryService(c)(transcript(),1,context())
    assert str(error.value) == 'summary_output_invalid_shape_extra'
    assert 'SECRET' not in repr(error.value)


@pytest.mark.parametrize('category', ['key_points', 'decisions'])
def test_nonaction_metadata_must_remain_null_even_when_original_text_mentions_it(category):
    value = dict(key_points=[], decisions=[], action_items=[])
    value[category] = [item()]
    with pytest.raises(SummaryFailure,match='summary_output_invalid_fields'):
        GroundedSummaryService(Completion(lambda _:json.dumps(value)))(transcript(),1,context())


def test_original_fragment_id_inside_valid_unit_is_not_itself_a_selectable_unit():
    t = transcript(['During review', 'do not', 'block the screen.'])
    value = item('seg1',owner=None,due_date=None)
    with pytest.raises(SummaryFailure,match='summary_output_invalid_refs'):
        GroundedSummaryService(Completion(lambda _:output(value)))(t,1,context())


def test_concise_topic_can_combine_units_without_losing_source_coverage():
    t = transcript(['We could explore', 'a textured shell.',
                    'The target price', 'is twenty credits.'])
    before = t.model_dump_json()
    def respond(data):
        assert [unit['segment_id'] for unit in data['segments']] == ['seg0', 'seg2']
        return json.dumps(dict(key_points=[dict(
            text='A textured shell was proposed; the target price is twenty credits.',
            source_segment_ids=['seg0', 'seg2'], owner=None, due_date=None)],
            decisions=[], action_items=[]))
    result = GroundedSummaryService(Completion(respond))(t, 1, context())
    assert len(result.key_points) == 1
    assert result.key_points[0].source_segment_ids == ['seg0', 'seg1', 'seg2', 'seg3']
    assert t.model_dump_json() == before
    validate_summary(t, result)


def test_prompt_change_invalidates_service_identity(monkeypatch):
    from meettrace_backend.summary import service
    original = GroundedSummaryService(Completion()).version
    monkeypatch.setattr(service, 'SYSTEM', service.SYSTEM + '\nAdditional policy revision.')
    assert GroundedSummaryService(Completion()).version != original
