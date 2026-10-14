import copy
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from meettrace_contracts import (Interval, Word, WordTimeline, SpeechIntervals, SpeakerTimeline, MeetingDetail, SummaryResult, ProcessingStatus, ExportResult, ListRequest, validate_summary, validate_export)
from meettrace_contracts.config import PublicConfig, load_config
from meettrace_contracts.examples import examples
from meettrace_contracts.schema import schemas

ROOT = Path(__file__).resolve().parents[2]

@pytest.mark.parametrize("name", ["normal", "silence", "processing_failed", "summary_failed"])
def test_examples_roundtrip(name):
    value = examples()[name]
    assert MeetingDetail.model_validate_json(value.model_dump_json()) == value

@pytest.mark.parametrize("start,end", [(0,0),(2,1),(-1,2),(float('nan'),2),(0,float('inf'))])
def test_invalid_intervals(start,end):
    with pytest.raises(ValidationError): Interval(start_sec=start,end_sec=end)

@pytest.mark.parametrize("values", [{"start_sec":None,"end_sec":1.0,"alignment_status":"failed"},{"start_sec":0.0,"end_sec":1.0,"alignment_status":"failed"},{"start_sec":None,"end_sec":None,"alignment_status":"aligned"},{"start_sec":0.0,"end_sec":0.0,"alignment_status":"aligned"}])
def test_alignment_failure_never_invents_time(values):
    with pytest.raises(ValidationError): Word(word_id="w",text="Hello",**values)

@pytest.mark.parametrize("change", [{"duration_sec":3600.1},{"upload_bytes":209715201},{"original_channels":3},{"duration_sec":0.0},{"upload_bytes":"10"},{"extra":1},{"contract_version":"2.0.0"}])
def test_audio_limits_and_strictness(change):
    payload=examples()['normal'].model_dump(); payload['audio'].update(change)
    with pytest.raises(ValidationError): MeetingDetail.model_validate(payload)

@pytest.mark.parametrize("mutation", ["duplicate_segment","unknown_speaker","duplicate_speaker","out_of_bounds","unordered","version","missing_source","meeting","stale"])
def test_cross_object_constraints(mutation):
    p=examples()['normal'].model_dump()
    if mutation=='duplicate_segment': p['transcript']['segments'].append(copy.deepcopy(p['transcript']['segments'][0]))
    if mutation=='unknown_speaker': p['transcript']['segments'][0]['speaker_id']='foreign'
    if mutation=='duplicate_speaker': p['transcript']['speakers'].append(copy.deepcopy(p['transcript']['speakers'][0]))
    if mutation=='out_of_bounds': p['transcript']['segments'][0]['end_sec']=21.0
    if mutation=='unordered': p['transcript']['segments'][1].update(start_sec=1.0,end_sec=2.0,alignment_status='aligned')
    if mutation=='version': p['summary']['transcript_revision']=2
    if mutation=='missing_source': p['summary']['action_items'][0]['source_segment_ids']=['foreign']
    if mutation=='meeting': p['summary']['meeting_id']='other'
    if mutation=='stale': p['processing'].update(summary_status='stale',summary_revision=None,status='processing',stage='summary')
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)

def test_empty_summary_for_silence_and_no_invented_actions():
    s=examples()['silence']; assert not s.transcript.segments and not s.summary.action_items
    p=s.summary.model_dump(); p['key_points']=[{'item_id':'k','text':'Invented','source_segment_ids':['missing']}]
    with pytest.raises(ValueError): validate_summary(s.transcript, SummaryResult.model_validate(p))

@pytest.mark.parametrize("intervals", [[{'start_sec':2.0,'end_sec':3.0},{'start_sec':1.0,'end_sec':2.0}],[{'start_sec':0.0,'end_sec':3.0},{'start_sec':2.0,'end_sec':4.0}],[{'start_sec':0.0,'end_sec':21.0}]])
def test_vad_interval_constraints(intervals):
    with pytest.raises(ValidationError): SpeechIntervals(meeting_id='m',duration_sec=20.0,model_version='v',intervals=intervals)

def test_speaker_overlaps_allowed_and_unknown_allowed():
    s=SpeakerTimeline(meeting_id='m',duration_sec=20.0,model_version='v',speakers=[{'speaker_id':'s','label':'Speaker 1'}],intervals=[{'start_sec':0.0,'end_sec':2.0,'speaker_id':'s','overlap':True,'needs_review':True},{'start_sec':1.0,'end_sec':3.0,'speaker_id':None,'overlap':True,'uncertain':True,'needs_review':True}])
    assert len(s.intervals)==2

def test_word_ids_are_unique():
    w={'word_id':'w','text':'a','start_sec':0.0,'end_sec':1.0,'alignment_status':'aligned'}
    with pytest.raises(ValidationError): WordTimeline(meeting_id='m',duration_sec=20.0,model_version='v',alignment_version='a',transcript_revision=1,words=[w,w])

@pytest.mark.parametrize("change", [{'error':None},{'transcript_revision':None},{'summary_revision':1}])
def test_partial_success_preserves_transcript(change):
    p=examples()['summary_failed'].processing.model_dump();p.update(change)
    with pytest.raises(ValidationError): ProcessingStatus.model_validate(p)

def test_export_version_and_summary_omission():
    n=examples()['normal']; e=ExportResult(meeting_id='mt_demo',transcript_revision=1,summary_revision=1,format='json',download_url='/api/v1/export/mock')
    validate_export(n.transcript,n.summary,e)
    e.summary_revision=None; validate_export(n.transcript,None,e)
    e.transcript_revision=2
    with pytest.raises(ValueError): validate_export(n.transcript,n.summary,e)

def test_export_rejects_stale_summary():
    n=examples()['normal'];e=ExportResult(meeting_id='mt_demo',transcript_revision=1,summary_revision=2,format='txt',download_url='/api/v1/export/mock')
    with pytest.raises(ValueError): validate_export(n.transcript,n.summary,e)

@pytest.mark.parametrize("change", [{'limit':0},{'limit':101},{'offset':-1},{'limit':'20'}])
def test_list_query_validation(change):
    with pytest.raises(ValidationError): ListRequest(**change)

def test_config_and_exported_artifacts_match():
    cfg=load_config(ROOT/'SystemCode/config/project.example.json'); assert cfg.audio.max_duration_sec==3600
    actual=json.loads((ROOT/'SystemCode/config/contracts.schema.json').read_text(encoding='utf-8-sig'))
    assert actual==schemas()
    fixture=json.loads((ROOT/'SystemCode/config/contract.examples.json').read_text(encoding='utf-8-sig'))
    assert fixture=={'synthetic':True,'scenarios':{k:v.model_dump(mode='json') for k,v in examples().items()}}

@pytest.mark.parametrize("key,value", [('sample_rate_hz',8000),('max_duration_sec',0),('channels',2),('formats',['wav'])])
def test_config_rejects_contract_drift(key,value):
    p=json.loads((ROOT/'SystemCode/config/project.example.json').read_text(encoding='utf-8-sig'));p['audio'][key]=value
    with pytest.raises(ValidationError): PublicConfig.model_validate(p)

@pytest.mark.parametrize('module,field,value', [('asr','owner','B'),('speaker','owner','A'),('vad','name','Whisper small'),('asr','development','training')])
def test_config_rejects_model_responsibility_drift(module,field,value):
    p=json.loads((ROOT/'SystemCode/config/project.example.json').read_text(encoding='utf-8-sig'));p['models'][module][field]=value
    with pytest.raises(ValidationError): PublicConfig.model_validate(p)

@pytest.mark.parametrize('field', ['title','original_filename'])
def test_blank_text_rejected(field):
    p=examples()['normal'].model_dump();p['audio'][field]=' \t '
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)

@pytest.mark.parametrize('change', [{'speaker_id':None,'needs_review':False},{'overlap':True,'needs_review':False},{'uncertain':True,'needs_review':False}])
def test_review_marker_required(change):
    p=examples()['normal'].model_dump();p['transcript']['segments'][0].update(change)
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)

def test_export_document_versions():
    from meettrace_contracts import ExportDocument
    n=examples()['normal']
    d=ExportDocument(meeting_id='mt_demo',transcript_revision=1,summary_revision=1,is_demo=True,transcript=n.transcript,summary=n.summary)
    assert d.is_demo
    p=d.model_dump();p['summary_revision']=2
    with pytest.raises(ValidationError): ExportDocument.model_validate(p)
    p=d.model_dump();p.update(summary=None,summary_revision=None)
    assert ExportDocument.model_validate(p).summary is None

def test_urls_are_same_origin():
    p=examples()['normal'].model_dump();p['audio']['audio_url']='https://evil.example/a'
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)

def test_failed_alignment_requires_review_even_with_known_speaker():
    p=examples()['normal'].model_dump()
    p['transcript']['segments'][0].update(alignment_status='failed',start_sec=None,end_sec=None,needs_review=False)
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)

@pytest.mark.parametrize('value', [True,1.0,'1'])
@pytest.mark.parametrize('field', ['original_channels','channels'])
def test_channel_literals_require_actual_integer(field,value):
    p=examples()['normal'].model_dump();p['audio'][field]=value
    with pytest.raises(ValidationError): MeetingDetail.model_validate(p)
    with pytest.raises(ValidationError): MeetingDetail.model_validate_json(json.dumps(p))

@pytest.mark.parametrize('field,value', [('sample_rate_hz',16000.0),('max_duration_sec',3600.0),('max_upload_bytes',209715200.0),('channels',True),('input_channels',[True,2]),('input_channels',[1.0,2]),('min_input_sample_rate_hz',8000.0),('max_input_sample_rate_hz',96000.0)])
def test_policy_literals_require_actual_integer(field,value):
    p=json.loads((ROOT/'SystemCode/config/project.example.json').read_text(encoding='utf-8-sig'));p['audio'][field]=value
    with pytest.raises(ValidationError): PublicConfig.model_validate(p)
    with pytest.raises(ValidationError): PublicConfig.model_validate_json(json.dumps(p))

@pytest.mark.parametrize('value', [0,1,'true','True',1.0])
def test_source_requirement_requires_actual_boolean(value):
    p=json.loads((ROOT/'SystemCode/config/project.example.json').read_text(encoding='utf-8-sig'));p['summary']['require_source_segment_ids']=value
    with pytest.raises(ValidationError): PublicConfig.model_validate(p)
    with pytest.raises(ValidationError): PublicConfig.model_validate_json(json.dumps(p))

@pytest.mark.parametrize('change', [{'error':{'code':'processing_failed','message':'wrong stage'}},{'stage':'done'},{'stage':'asr'}])
def test_partial_success_requires_summary_stage_and_error(change):
    p=examples()['summary_failed'].processing.model_dump();p.update(change)
    with pytest.raises(ValidationError): ProcessingStatus.model_validate(p)
