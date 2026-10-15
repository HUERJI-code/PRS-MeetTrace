"""Original synthetic tests; no weights, GPU, AMI, network or real transcripts."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import threading
import time
import wave
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'experiments'))
from meettrace_alignment_audit import evidence as e
from meettrace_alignment_audit import oracle as o
from meettrace_alignment_audit import cli,audit,protocol
from meettrace_alignment.ctc import candidates
from meettrace_backend.pipeline.contracts import Context
from meettrace_data.io import DataError


def context():return Context(threading.Event(),time.monotonic()+60)
def word(text='A',index=0):return NS(text=text,word_id=f'w-{index}')
def event(text='A',start=1.,end=1.1,agent='x'):return {'text':text,'time':{'start_sec':start,'end_sec':end},'agent':agent}
def detail(reasons=(),geo=.4,peak=.8,start=1.,end=1.1):
    return {'reasons':sorted(reasons),'characters':[{'geometric_posterior':geo,'peak_posterior':peak,'occupied_frames':1}],
            'candidate_start_sec':start,'candidate_end_sec':end}
def row(reasons=('low_character_posterior',),**kwargs):
    d=detail(reasons);pair={'word_index':0,'start_sec':1.,'end_sec':1.1,'token':'a'}
    return e.word_evidence(0,word(),d,[{**d['characters'][0],'argmax_agreement_fraction':1.}],
        kwargs.get('global_labels',['equal']),kwargs.get('local_labels',['equal']),[pair],kwargs.get('local_pairs',[pair]),
        kwargs.get('greedy',[{'text':'A','start_sec':1.,'end_sec':1.1}]),[d,d],0,[word()],[])


@pytest.mark.parametrize('arm,expected',[
    ('v1',False),('no_geo',True),('geo_020',True),('no_peak_negative_control',False),
    ('no_duration',False),('no_posterior_joint_stress',True)])
def test_fixed_geo_ablation(arm,expected):assert e.ablation_accept(detail(['low_character_posterior']),arm)==expected


def test_joint_stress_retains_hard_and_time_failures():
    d=detail(['low_character_posterior','low_character_peak'],.1,.15)
    assert not e.ablation_accept(d,'no_geo')
    assert not e.ablation_accept(d,'no_peak_negative_control')
    assert e.ablation_accept(d,'no_posterior_joint_stress')
    for hard in ('unsupported_word','no_ctc_path','long_internal_blank','long_word_span','long_character_occupancy'):
        assert not e.ablation_accept(detail(d['reasons']+[hard]),'no_posterior_joint_stress')


def test_no_duration_does_not_remove_posterior():
    assert e.ablation_accept(detail(['long_internal_blank']),'no_duration')
    assert not e.ablation_accept(detail(['long_internal_blank','low_character_peak']),'no_duration')


def test_direct_character_probabilities_and_negative_control():
    p=np.log(np.array([[.05,.95],[.2,.8],[.6,.4]],np.float32));centers=199.5+np.arange(3)*320
    words=[word()];stored,ctc=candidates(words,{'<pad>':0,'A':1},p,centers,1.,context())
    chars=e.detailed_path(words,p,centers,{'<pad>':0,'A':1},stored,ctc,context())[0]
    for c in chars:
        assert c['geometric_posterior']<=c['arithmetic_posterior']+1e-12<=c['peak_posterior']+2e-12
    assert e.ablation_accept(stored[0],'v1')==e.ablation_accept(stored[0],'no_peak_negative_control')
    bad={**ctc,'best_path_log_score':ctc['best_path_log_score']+1}
    with pytest.raises(DataError):e.detailed_path(words,p,centers,{'<pad>':0,'A':1},stored,bad,context())


def test_greedy_repeated_letter_across_blank_and_word_boundary():
    ids=[1,1,0,1,2,1,1,0];p=np.full((len(ids),3),-20.);p[np.arange(len(ids)),ids]=0
    result,_=e.greedy_words(p,199.5+320*np.arange(len(ids)),{'<pad>':0,'A':1,'|':2})
    assert [r['text'] for r in result]==['AA','A']
    assert result[0]['characters'][0]['last']==1
    assert result[0]['characters'][1]['first']==3


def test_multi_normalized_tokens_keep_same_owner():
    tags,pairs=e.opcode_labels([event('red'),event('blue',2,2.1),event('green',3,3.1)],[word('red-blue'),word('wrong',1)])
    assert tags==[['equal'],['replace']]
    assert [p['word_index'] for p in pairs]==[0,0]
    assert [p['reference_index'] for p in pairs]==[0,1]


def test_threshold_suspicion_requires_local_position_and_stability():
    assert row()['support_category']=='threshold_only_suspected'
    far=[{'word_index':0,'start_sec':5.,'end_sec':5.1,'token':'a'}]
    assert row(local_pairs=far)['support_category']!='threshold_only_suspected'
    assert row(greedy=[])['support_category']!='threshold_only_suspected'
    assert row(local_labels=['replace'])['support_category']=='editpath_or_repeat_ambiguous'


def test_greedy_near_is_interval_intersection_not_midpoint():
    r=row(greedy=[{'text':'A','start_sec':0.,'end_sec':1.}])
    assert r['greedy_exact_near'] # midpoints .5 and 1.05 differ by more than .25.


def test_samples_deterministic_deduplicated_and_population_separate():
    rows=[]
    for i in range(12):
        r=row();r['word_id']=f'w-{i:02d}';r['repeated_context']=True;rows.append(r)
    a,counts=e.select_samples('synthetic',rows);b,_=e.select_samples('synthetic',list(reversed(rows)))
    assert a==b and len({v['row']['word_id'] for v in a})==len(a)
    assert counts['geo_only_near_035']==counts['repeated_failed']==12
    assert 3<=len(a)<=6
    assert any(len(v['selection_strata'])==2 for v in a) or len(a)==6
    assert e.summarize(rows)['ablations']['no_peak_negative_control']['newly_accepted']==0


def test_window_reference_midpoint_boundary_and_core_overlap():
    events=[event('a',-.1,.1),event('b',1.,2.),event('c',29.,31.)]
    assert [v['text'] for v in o.window_events(events,0,30)]==['a','b']
    assert o.in_core(event('x',2,28),0,30)
    assert not o.in_core(event('x',1.99,28),0,30)
    assert o.other_speaker_overlap(event('x',2,3,'x'),[event('y',2.99,4,'y')])
    assert not o.other_speaker_overlap(event('x',2,3,'x'),[event('y',3,4,'y'),event('z',2,3,'x')])


def test_oracle_selection_repeatable_no_edge_windows():
    groups=[(i*480000,(i+1)*480000,[word('A',j) for j in range(25)]) for i in range(6)]
    events=[event('A',i*30+3+j*.5,i*30+3.1+j*.5) for i in range(6) for j in range(25)]
    chosen=o.select_windows('synthetic',groups,events)
    assert chosen==o.select_windows('synthetic',groups,events)
    assert len(chosen)==2 and all(0<i<5 for i in chosen)
    with pytest.raises(DataError):o.select_windows('synthetic',groups,[])


def test_oracle_summary_overlap_subsets_and_no_accuracy_claim():
    p={'other_speaker_reference_overlap':True,'unique_context':True,'unique_context_nonoverlap':False,
        'asr_target':{'passed':False,'min_geo':.1},'reference_target':{'passed':True,'min_geo':.8,'reference_midpoint_difference':2.}}
    result=o.oracle_summary([{'core_equal_pairs':[p],'asr_target_control_exact':True,'boundary_reference_words':2}])
    assert result['subsets']['core_equal']['newly_pass_reference_target']==1
    assert result['subsets']['unique_context_nonoverlap']['token_pairs']==0
    assert result['subsets']['core_equal']['reference_target_pass_but_midpoint_over_1s']==1


def test_paired_oracle_exact_asr_control_and_failure_preserved(monkeypatch):
    words=[word('B',i) for i in range(3)]
    item=NS(recording=NS(meeting_id='synth',normalized_samples=1440000,duration_sec=90.),recognition=NS(words=words),
        chunks=[{'start_sample':i*480000,'end_sample':(i+1)*480000,'text':'B'} for i in range(3)])
    centers=199.5+320*np.arange((1440000-400)//320+1)
    p=np.log(np.tile([.97,.01,.01,.01],(len(centers),1))).astype(np.float32);p[1650]=np.log([.01,.97,.01,.01])
    vocab={'<pad>':0,'A':1,'B':2,'|':3};probs,grid=o.select_global_frames(p,centers,480000,960000)
    original,ctc=candidates([words[1]],vocab,probs,grid,90.,context())
    old={'words':[{},*original,{}],'windows':[{}, {'ctc':ctc},{}]}
    monkeypatch.setattr(o,'select_windows',lambda *_:[1])
    snapshot=json.dumps(old,sort_keys=True)
    result=o.paired_oracle(item,[event('A',33.,33.1)],p,centers,vocab,old,context())
    assert result[0]['asr_target_control_exact'] and not result[0]['core_equal_pairs'] # B vs A is not a lexical equal pair.
    assert result[0]['asr_target']==original
    assert result[0]['asr_target'][0]['text']=='B' and result[0]['asr_target'][0]['reasons']
    assert result[0]['reference_target'][0]['text']=='A' and not result[0]['reference_target'][0]['reasons']
    assert result[0]['reference_target'][0]['word_id'].startswith('oracle-')
    assert [(w.word_id,w.text) for w in item.recognition.words]==[(f'w-{i}','B') for i in range(3)]
    assert json.dumps(old,sort_keys=True)==snapshot and 'timeline' not in result[0]
    old['windows'][1]['ctc']={}
    with pytest.raises(DataError):o.paired_oracle(item,[event('A',33.,33.1)],p,centers,vocab,old,context())


@pytest.mark.parametrize('cancelled',[False,True])
def test_failed_or_cancelled_cli_never_success_summary(tmp_path,monkeypatch,cancelled):
    out=tmp_path/'audit';monkeypatch.setattr(cli,'dataset_path',lambda v:out if v=='out' else tmp_path)
    def fail(*args):raise InterruptedError() if cancelled else DataError('bad hash')
    monkeypatch.setattr(cli,'audit',fail)
    assert cli.main(['--output','out'])==(130 if cancelled else 1)
    assert not (out/'summary.json').exists()
    assert json.loads((out/'failure.json').read_text())['no_success_summary_published']
    assert cli.main(['--output','out'])==1


def test_input_hash_rejected_before_native_or_reference(tmp_path,monkeypatch):
    (tmp_path/'prediction-summary.json').write_text('{}')
    monkeypatch.setattr(audit,'digest',lambda path:'wrong')
    monkeypatch.setattr(audit,'bind_native',lambda _:pytest.fail('native must not be called'))
    with pytest.raises(DataError):audit.load_inputs(tmp_path,context())


def test_vocabulary_bytes_and_hash_both_required(tmp_path,monkeypatch):
    path=tmp_path/'vocab.json';path.write_text('{"A":1}')
    monkeypatch.setattr(audit,'model_path',lambda:tmp_path)
    from meettrace_data.io import digest
    lock={'files':{'vocab.json':{'bytes':path.stat().st_size,'sha256':digest(path)}}}
    monkeypatch.setattr(audit,'LOCK',lock)
    assert audit.load_vocab()=={'A':1}
    path.write_text('{"B":1}')
    with pytest.raises(DataError):audit.load_vocab()
    path.write_text('{}')
    with pytest.raises(DataError):audit.load_vocab()


def test_html_escapes_text_and_copies_exact_pcm(tmp_path):
    source=tmp_path/'source.wav';pcm=np.arange(480000,dtype=np.int16).tobytes()
    with wave.open(str(source),'wb') as w:w.setparams((1,2,16000,0,'NONE',''));w.writeframes(pcm)
    words=[word('<script>')];item=NS(recording=NS(meeting_id='synth',normalized_path=source,normalized_samples=480000),
        recognition=NS(words=words),chunks=[{'start_sample':0,'end_sample':480000,'text':'<script>'}])
    r=row();r.update(text='<script>',candidate_start_sec=None,candidate_end_sec=None,matched_reference_pairs=[],local_matched_reference_pairs=[])
    audit.review_html(item,[],[r],[{'row':r,'selection_strata':['control']}],[],tmp_path,context())
    page=(tmp_path/'synth.html').read_text()
    assert '&lt;script&gt;' in page and '<script>' not in page
    with wave.open(str(tmp_path/'synth.source-000.wav'),'rb') as w:assert w.readframes(w.getnframes())==pcm


def test_historical_identity_unchanged_and_audit_source_bound():
    from meettrace_alignment.window_experiment import experiment_identity
    binding=json.loads((protocol.ROOT/'binding.json').read_text())
    assert experiment_identity()==binding['comparison_identity']
    assert 'run_alignment_audit.py' in protocol.sources()
    assert protocol.identity()==protocol.identity()
