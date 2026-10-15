"""Original PCM/emissions only; v1 defaults are never mutated by this experiment."""
from dataclasses import replace
import json
from pathlib import Path
import threading
import time
import wave
import numpy as np
import pytest
from meettrace_asr.config import canonical_hash
from meettrace_backend.pipeline.contracts import Context,Cancelled,Recording,Recognition,RecognizedWord
from meettrace_contracts import WordTimeline,Word
from meettrace_data.io import DataError,digest,write_json
from meettrace_alignment.cli import speech_for
from meettrace_alignment.config import POLICY
from meettrace_alignment.dev import BoundInput
from meettrace_alignment.runtime import CtcAlignmentService
from meettrace_alignment import window_experiment as experiment
from meettrace_alignment import window_diagnostics as diagnostic


def context():return Context(threading.Event(),time.monotonic()+30)


class Stub:
    vocab = {'A':1,'B':2,'|':3}
    def emissions(self,path,samples,ctx,progress=None):
        ctx.check()
        count=max(0,(samples-400)//320+1)
        p=np.full((count,4),.01/3)
        if count:p[:,0]=.99
        for index,label in [(10,1),(1490,3),(1510,1)]:
            if index<count:p[index,:]=.01/3;p[index,label]=.99
        return np.log(p),199.5+np.arange(count)*320,{'windows':[]}


def fixture(tmp_path,counts=(480000,480000),texts=('A','A')):
    path=tmp_path/'original.wav';samples=sum(counts)
    with wave.open(str(path),'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE','not compressed'));wav.writeframes(np.arange(samples,dtype='<i2').tobytes())
    rec=Recording(meeting_id='original',duration_sec=samples/16000,normalized_path=path,
        normalized_sha256=digest(path),normalized_samples=samples)
    tokens=' '.join(texts).split()
    hyp=Recognition(meeting_id=rec.meeting_id,duration_sec=rec.duration_sec,model_version='original-asr',
        words=[RecognizedWord(word_id=f'unchanged-{i}',text=t) for i,t in enumerate(tokens)])
    start=0;chunks=[]
    for count,text in zip(counts,texts,strict=True):
        chunks.append({'start_sample':start,'end_sample':start+count,'text':text});start+=count
    item=BoundInput(rec,hyp,tuple(chunks))
    timeline,details=CtcAlignmentService(Stub(),hyp.model_version).align(rec,speech_for(rec),hyp,1,context())
    return item,{'original':{'timeline':timeline,'diagnostics':details}}


@pytest.mark.parametrize('samples',[1,399,400,480000,480001,480079,480080,480399,480400,960000,960010,1000000])
def test_exact_valid_support_subset_and_boundary_accounting(samples):
    centers=199.5+np.arange(max(0,(samples-400)//320+1))*320
    p=np.arange(len(centers)*4).reshape((-1,4))
    groups=[(s,min(s+480000,samples),[]) for s in range(0,samples,480000)]
    selected=[]
    for start,end,_ in groups:
        values,local=experiment.select_global_frames(p,centers,start,end)
        assert np.array_equal(local,start+199.5+np.arange(max(0,(end-start-400)//320+1))*320)
        if len(local):assert local[0]-199.5>=start and local[-1]-199.5+400<=end
        selected.extend(local)
    dropped=experiment.cross_support_frames(centers,groups)
    assert len(selected)+len(dropped)==len(centers) and len(set(selected))==len(selected)
    assert set(selected)|{d['center_sample'] for d in dropped}==set(centers)


def test_corrupt_grid_rejected():
    with pytest.raises(DataError):experiment.select_global_frames(np.zeros((2,4)),np.array([199.5,520.5]),0,1040)
    with pytest.raises(DataError):experiment.select_global_frames(np.zeros((1,4)),np.array([199.5]),1,400)


def test_both_arms_preserve_words_pcm_offset_and_global_control(tmp_path):
    item,baseline=fixture(tmp_path);out=tmp_path/'output';out.mkdir()
    results=experiment.execute(Stub(),[item],baseline,out,context())
    assert results[0]['global_control_exact'] is True
    assert results[0]['global_frames']==2999 and results[0]['selected_local_frames']==2998
    assert len(results[0]['discarded_cross_support_frames'])==1
    for arm in ('A','B'):
        timeline=WordTimeline.model_validate_json((out/f'original.{arm}.words.json').read_text())
        assert [(w.word_id,w.text) for w in timeline.words]==[(w.word_id,w.text) for w in item.recognition.words]
        assert timeline.model_version=='original-asr' and timeline.transcript_revision==1
        assert timeline.words[1].start_sec==pytest.approx(30+(199.5+10*320-160)/16000)
        assert results[0]['arms'][arm]['source_disjoint']==0
    with wave.open(str(out/'original.source-001.wav'),'rb') as wav:raw=wav.readframes(wav.getnframes())
    with wave.open(str(item.recording.normalized_path),'rb') as wav:wav.setpos(480000);expected=wav.readframes(480000)
    assert raw==expected
    with np.load(out/'original.global-emissions.npz') as cached:
        assert np.array_equal(cached['centers'],199.5+np.arange(2999)*320)


def test_short_tail_empty_punctuation_oov_and_repeated_letters(tmp_path):
    item,baseline=fixture(tmp_path,counts=(480000,1),texts=('AA ... A2',''))
    out=tmp_path/'output';out.mkdir()
    experiment.execute(Stub(),[item],baseline,out,context())
    for arm in ('A','B'):
        timeline=WordTimeline.model_validate_json((out/f'original.{arm}.words.json').read_text())
        assert [w.text for w in timeline.words]==['AA','...','A2']
        assert all(w.alignment_status=='failed' and w.start_sec is w.end_sec is None for w in timeline.words)
        details=json.loads((out/f'original.{arm}.diagnostics.json').read_text())
        assert details['words'][1]['reasons']==['unsupported_word']
        assert details['windows'][-1]['word_count']==0


def test_wrong_word_slice_or_noncontiguous_window_before_inference(tmp_path):
    item,baseline=fixture(tmp_path)
    for field,value in [('text','B'),('start_sample',320)]:
        chunks=[dict(c) for c in item.chunks];chunks[0][field]=value
        with pytest.raises(DataError):list(experiment.source_groups(replace(item,chunks=tuple(chunks))))


def test_corrupt_global_control_and_cancel_no_complete_publication(tmp_path):
    item,baseline=fixture(tmp_path);out=tmp_path/'output';out.mkdir()
    baseline['original']['diagnostics']['ctc']['best_path_log_score']=0.0
    with pytest.raises(DataError,match='exactly reproduce'):
        experiment.execute(Stub(),[item],baseline,out,context())
    assert not list(out.glob('*.words.json'))
    ctx=context();ctx.stop.set()
    with pytest.raises(Cancelled):experiment.execute(Stub(),[item],baseline,out,ctx)


def test_restore_has_exact_offset_and_rejects_unvalidated_crossing(tmp_path):
    item,baseline=fixture(tmp_path,counts=(1040,),texts=('A',))
    local=baseline['original']['timeline'];details=baseline['original']['diagnostics']
    restored,private=experiment.restore_window(local,details,480000,481040,60.)
    assert restored[0].start_sec is None or restored[0].start_sec==local.words[0].start_sec+30
    bad=local.model_copy(update={'words':[Word(word_id='x',text='A',alignment_status='aligned',start_sec=0.,end_sec=1.)]})
    with pytest.raises(DataError,match='crossed'):experiment.restore_window(bad,details,0,1040,60.)


def timeline(texts,statuses,starts):
    return WordTimeline(meeting_id='m',duration_sec=100.,model_version='asr',alignment_version='align',transcript_revision=1,
        words=[Word(word_id=f'id{i}',text=t,alignment_status=s,start_sec=a if s=='aligned' else None,
            end_sec=a+.1 if s=='aligned' else None) for i,(t,s,a) in enumerate(zip(texts,statuses,starts))])


def test_common_new_lost_grouping_tails_and_actual_pooling():
    old=timeline(['A','B','A'],['aligned','failed','aligned'],[1.,2.,5.])
    new=timeline(['A','B','A'],['aligned','aligned','failed'],[1.2,9.,5.])
    pairs=[{'word_index':i,'token':'a','start_sec':a,'end_sec':a+.1} for i,a in enumerate([1.,2.,5.])]
    summary,raw=diagnostic.grouped_metrics(pairs,old,new)
    assert summary['common_v1']['count']==summary['common_arm']['count']==1
    assert summary['new_arm']['over_2_seconds']==1 and summary['lost_v1']['count']==1
    change=experiment.compare_predictions(old,new)
    assert (change['common_candidates'],change['new_candidates'],change['lost_candidates'])==(1,1,1)
    actual=diagnostic.measure_summary(raw['common_arm']+raw['new_arm'])
    assert actual['median']==pytest.approx(3.6) and actual['count']==2
    assert diagnostic.measure_summary([])['median'] is None


def test_equal_pairs_repeated_words_and_split_tokens_ignore_time_in_matching():
    reference={'speakers':[{'agent':'A','words':[{'lexical':True,'text':t,'time':{'start_sec':float(i),'end_sec':i+.1}}
        for i,t in enumerate(['A','A','one-two'])]}]}
    hyp=Recognition(meeting_id='m',duration_sec=10.,model_version='asr',words=[RecognizedWord(word_id=str(i),text=t) for i,t in enumerate(['A','one-two'])])
    pairs=diagnostic.equal_pairs(reference,hyp)
    assert [p['token'] for p in pairs]==['a','one','two']
    assert [p['word_index'] for p in pairs]==[0,1,1]


@pytest.mark.parametrize('failure',['cancel','error'])
def test_cli_partial_failure_no_marker_and_no_reference_import(tmp_path,monkeypatch,failure):
    from meettrace_alignment import window_cli as cli
    item,baseline=fixture(tmp_path)
    monkeypatch.setattr(cli,'dataset_path',lambda p:tmp_path/p)
    monkeypatch.setattr(cli,'bind_native',lambda ctx:([item],{}))
    monkeypatch.setattr(cli,'bind_baseline',lambda ctx:(baseline,{}))
    monkeypatch.setattr(cli,'Runtime',lambda ctx:Stub())
    def fail(runtime,bound,baseline,out,ctx):
        write_json(out/'partial.json',{'partial':True})
        raise Cancelled() if failure=='cancel' else DataError()
    monkeypatch.setattr(cli,'execute',fail)
    def forbidden(*args):raise AssertionError('reference body opened during inference')
    monkeypatch.setattr(diagnostic,'diagnose',forbidden)
    assert cli.main(['infer','--output','run'])==(130 if failure=='cancel' else 1)
    assert (tmp_path/'run/partial.json').exists()
    assert not (tmp_path/'run/prediction-summary.json').exists()
    assert json.loads((tmp_path/'run/failure.json').read_text())['no_success_summary_published']


def test_diagnostic_rejects_missing_complete_marker_before_any_reference(tmp_path,monkeypatch):
    item,baseline=fixture(tmp_path)
    (tmp_path/'prediction-summary.json').write_text(json.dumps({'all_predictions_published':False}))
    with pytest.raises(DataError,match='complete frozen'):
        diagnostic.load_predictions(tmp_path,[item],baseline,{}, {},context())


def test_html_escapes_text_and_restores_audio_context(tmp_path):
    item,baseline=fixture(tmp_path,counts=(480000,),texts=('A',))
    out=tmp_path/'review';out.mkdir()
    run=tmp_path/'run';run.mkdir()
    experiment.execute(Stub(),[item],baseline,run,context())
    pred={'original':{key:baseline['original']['timeline'] for key in ('v1','A','B')}}
    reference={'original':{'speakers':[{'words':[{'lexical':True,'text':'<script>','time':{'start_sec':1.,'end_sec':1.1}}]}]}}
    diagnostic.review_html([item],pred,reference,{'original':[]},[{'meeting_id':'original','chunk':0,'reasons':['all']}],run,out,context())
    page=(out/'index.html').read_text(encoding='utf8')
    assert '&lt;script&gt;' in page and '<script>' not in page and 'No subjective listening performed' in page


@pytest.mark.parametrize('change',['native','baseline','emissions','timeline'])
def test_complete_publication_binding_and_hashes_before_reference(tmp_path,change):
    item,baseline=fixture(tmp_path);out=tmp_path/'run';out.mkdir()
    meetings=experiment.execute(Stub(),[item],baseline,out,context())
    native,old={'native':'identity'},{'baseline':'identity'}
    summary={'all_predictions_published':True,'reference_body_accessed':False,
        'experiment_identity_sha256':experiment.experiment_identity(),'v1_quality_policy':POLICY,
        'model_lock_sha256':canonical_hash(diagnostic.LOCK),'native_binding':native,'baseline_binding':old,'meetings':meetings}
    if change=='native':summary['native_binding']={}
    if change=='baseline':summary['baseline_binding']={}
    if change in ('emissions','timeline'):
        path=out/('original.global-emissions.npz' if change=='emissions' else 'original.A.words.json')
        if change=='emissions':
            with path.open('ab') as stream:stream.write(b'changed')
        else:
            value=json.loads(path.read_text());value['words'][0]['text']='B';path.write_text(json.dumps(value))
    write_json(out/'prediction-summary.json',summary)
    with pytest.raises(DataError):diagnostic.load_predictions(out,[item],baseline,native,old,context())


def test_real_execution_cancellation_preserves_partial_arm_without_success_marker(tmp_path,monkeypatch):
    from meettrace_alignment import window_cli as cli
    item,baseline=fixture(tmp_path)
    monkeypatch.setattr(cli,'dataset_path',lambda p:tmp_path/p)
    monkeypatch.setattr(cli,'bind_native',lambda ctx:([item],{}))
    monkeypatch.setattr(cli,'bind_baseline',lambda ctx:(baseline,{}))
    class Stop(Stub):
        calls=0
        def emissions(self,path,samples,ctx,progress=None):
            result=super().emissions(path,samples,ctx,progress);self.calls+=1
            if self.calls==2:ctx.stop.set()
            return result
    monkeypatch.setattr(cli,'Runtime',lambda ctx:Stop())
    assert cli.main(['infer','--output','cancelled'])==130
    assert (tmp_path/'cancelled/original.A.words.json').exists()
    assert not (tmp_path/'cancelled/original.B.words.json').exists()
    assert not (tmp_path/'cancelled/prediction-summary.json').exists()


def test_diagnostic_publication_gate_before_reference_constructor(tmp_path,monkeypatch):
    item,baseline=fixture(tmp_path);out=tmp_path/'review';out.mkdir()
    monkeypatch.setattr(diagnostic,'bind_native',lambda ctx:([item],{}))
    monkeypatch.setattr(diagnostic,'bind_baseline',lambda ctx:(baseline,{}))
    def forbidden(*args):raise AssertionError('reference constructor accessed early')
    monkeypatch.setattr(diagnostic,'SharedDataset',forbidden)
    (tmp_path/'prediction-summary.json').write_text(json.dumps({'all_predictions_published':False}))
    with pytest.raises(DataError,match='complete frozen'):diagnostic.diagnose(tmp_path,out,context())


def test_tail_review_selection_is_systematic_and_fixed_cases_preserved(tmp_path,monkeypatch):
    item,baseline=fixture(tmp_path,texts=('A','A'))
    baseline['original']['diagnostics']['native_source_window_review']={'disjoint_words':[{'word_id':'unchanged-0'}]}
    old=baseline['original']['timeline']
    new=old.model_copy(update={'words':[old.words[0],old.words[1].model_copy(update={'start_sec':35.,'end_sec':35.1})]})
    pairs={'original':[{'word_index':0,'token':'a','start_sec':.2,'end_sec':.3},
                       {'word_index':1,'token':'a','start_sec':30.2,'end_sec':30.3}]}
    (tmp_path/'dev.binding.json').write_text(json.dumps({'smoke_cases':[{'case_id':'original-c000','chunk':0,'reasons':['fixed']}]}))
    monkeypatch.setattr(diagnostic,'MODULE',tmp_path)
    selection=diagnostic.review_selection([item],baseline,{'original':{'v1':old,'A':new,'B':new}},pairs,tmp_path)
    assert selection[0]['chunk']==0 and 'old_source_disjoint' in selection[0]['reasons']
    assert 'fixed_smoke_fixed' in selection[0]['reasons']
    assert selection[1]['chunk']==1 and 'A_all_reference_tail_over_2s' in selection[1]['reasons']
    assert 'B_new_or_worse_reference_tail_over_1s' in selection[1]['reasons']


def test_explicit_cli_help_from_other_cwd(tmp_path):
    import subprocess,sys
    script=Path(__file__).resolve().parents[1]/'models/alignment/run_window_comparison.py'
    result=subprocess.run([sys.executable,str(script),'--help'],cwd=tmp_path,capture_output=True,text=True,timeout=20)
    assert result.returncode==0 and 'infer' in result.stdout and 'diagnose' in result.stdout
