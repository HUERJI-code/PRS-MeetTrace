"""Reference-free mask publication and strict semantic reload."""
import numpy as np
from meettrace_asr.config import canonical_hash
from meettrace_data.io import DataError, write_json
from . import protocol as p
from .gates import project,counts


def input_paths(mid):
    folder='smoke-v1' if mid=='ES2011a' else 'full-v1'
    root=p.REPOSITORY/'Dataset/runs/ft-alignment'
    return {'prediction':root/'asr-v1'/f'{mid}.prediction.json',
            'timeline':root/folder/f'{mid}.ft.words.json','diagnostics':root/folder/f'{mid}.ft.diagnostics.json',
            'emissions':root/folder/f'{mid}.global-emissions.npz'}


def load_input(mid,context):
    paths=input_paths(mid);prediction=p.read(paths['prediction']);timeline=p.read(paths['timeline']);diag=p.read(paths['diagnostics'])
    if timeline['meeting_id']!=mid or timeline['model_version']!=prediction['model_version'] or timeline['duration_sec']!=prediction['duration_sec']:raise DataError('input meeting/version/duration differs')
    expected=[{'word_id':f'asr-{i:06d}','text':text} for i,text in enumerate(prediction['text'].split())]
    if [{k:w[k] for k in ('word_id','text')} for w in timeline['words']]!=expected:raise DataError('ASR word identity/order differs')
    if prediction['text']!=' '.join(c['text'] for c in prediction['chunks'] if c['text']):raise DataError('ASR chunks differ')
    if diag['audio_sha256']!=prediction['audio_sha256'] or diag['normalized_samples']!=prediction['samples']:raise DataError('audio provenance differs')
    with np.load(paths['emissions'],allow_pickle=False) as arrays:
        if set(arrays.files)!={'log_probs','centers'}:raise DataError('emissions members differ')
        probs,centers=arrays['log_probs'],arrays['centers'];frames=max(0,(prediction['samples']-400)//320+1)
        if (probs.dtype!=np.float32 or centers.dtype!=np.float64 or probs.shape!=(frames,32) or centers.shape!=(frames,)
                or not np.isfinite(probs).all() or np.any(probs>1e-5)
                or not np.allclose(np.exp(probs.astype(np.float64)).sum(1),1,atol=1e-4)
                or not np.array_equal(centers,199.5+320*np.arange(frames)) or diag['ctc']['frames']!=frames):raise DataError('frozen emission geometry/probability differs')
    baseline=[not d['reasons'] for d in diag['words']]
    original,_=project(timeline,diag['words'],p.ARMS[0],timeline['alignment_version'])
    if original!=timeline:raise DataError('baseline public timeline does not reproduce')
    return prediction,timeline,diag,baseline


def version(arm,stamp):return 'threshold-ablation-v1-'+canonical_hash({'arm':arm,'freeze':stamp})[:32]


def artifact_names():
    return {f'{mid}.{arm["id"]}.{suffix}.json' for mid in p.MEETINGS for arm in p.ARMS for suffix in ('words','mask')}


def verify_outputs(out,summary,context):
    expected=artifact_names()
    if set(summary['files_sha256'])!=expected:raise DataError('blind artifact manifest differs')
    allowed=expected|({'blind-summary.json'} if (out/'blind-summary.json').exists() else set())
    if {x.name for x in out.iterdir()}!=allowed:raise DataError('blind file set differs')
    rows=[]
    for mid in p.MEETINGS:
        prediction,timeline,diag,baseline=load_input(mid,context)
        per=[]
        for arm in p.ARMS:
            values=project(timeline,diag['words'],arm,version(arm,summary['freeze']))
            for suffix,value in zip(('words','mask'),values,strict=True):
                name=f'{mid}.{arm["id"]}.{suffix}.json'
                if p.digest(out/name,context)!=summary['files_sha256'][name] or p.read(out/name)!=value:raise DataError('blind output semantic/hash mismatch')
            per.append({'arm':arm['id'],**counts(diag['words'],values[1]['mask'],baseline,prediction,values[1]['reasons'])})
        masks={a['id']:p.read(out/f'{mid}.{a["id"]}.mask.json')['mask'] for a in p.ARMS}
        for a in p.ARMS:
            for b in p.ARMS:
                if a['geo']>=b['geo'] and a['peak']>=b['peak'] and any(x and not y for x,y in zip(masks[a['id']],masks[b['id']],strict=True)):raise DataError('nonmonotone threshold masks')
            if a['geo']>=.2 and masks[a['id']]!=masks[a['id'][:4]+'p20']:raise DataError('mathematically redundant score control differs')
        if masks['g50-p00']!=masks['g50-p20']:raise DataError('peak-only negative control differs')
        rows.append({'meeting_id':mid,'raw_identity_sha256':canonical_hash(diag),'arms':per})
    if summary['meetings']!=rows or summary['pooled']!=pool_counts(rows):raise DataError('blind summary statistics differ')
    return rows


def pool_counts(rows):
    result=[]
    for index,arm in enumerate(p.ARMS):
        values=[row['arms'][index] for row in rows]
        item={'arm':arm['id'],**{key:sum(v[key] for v in values) for key in ('raw','supported','unsupported','normalized_characters','candidates','retained','new','lost')}}
        item['candidate_fraction']=item['candidates']/item['raw'] if item['raw'] else None
        item['supported_candidate_fraction']=item['candidates']/item['supported'] if item['supported'] else None
        item['source_disjoint']=[{'meeting_id':row['meeting_id'],**d} for row,v in zip(rows,values,strict=True) for d in v['source_disjoint']]
        result.append(item)
    return result


EXPECTED=(16135,8195,62578,113)
EXPECTED_ANOMALIES=(2,10.102468749999957)


def check_history(context):
    # Verify the historical summary chain without invoking its HEAD-sensitive loader.
    root=p.REPOSITORY/'Dataset/runs/ft-alignment'
    asr=p.read(root/'asr-v1/asr-summary.json');smoke=p.read(root/'smoke-v1/alignment-summary.json');full=p.read(root/'full-v1/alignment-summary.json')
    for value in (asr,smoke,full):
        if not value['all_predictions_published'] or value['reference_body_accessed'] or value['freeze']['code_sha']!='1da86ae9e90db2ed17beb6669ea4089b299c027f':raise DataError('historical prediction barrier/freeze differs')
    if (smoke['asr_summary_sha256']!=p.digest(root/'asr-v1/asr-summary.json',context)
            or full['asr_summary_sha256']!=smoke['asr_summary_sha256']
            or full['smoke_summary_sha256']!=p.digest(root/'smoke-v1/alignment-summary.json',context)):raise DataError('historical summary chain differs')


def blind(out,context):
    p.validate(context);stamp=p.freeze();check_history(context)
    out.mkdir(parents=True,exist_ok=False);files={};rows=[]
    for mid in p.MEETINGS:
        prediction,timeline,diag,baseline=load_input(mid,context);per=[]
        for arm in p.ARMS:
            words,mask=project(timeline,diag['words'],arm,version(arm,stamp))
            for suffix,value in (('words',words),('mask',mask)):
                context.check();name=f'{mid}.{arm["id"]}.{suffix}.json';write_json(out/name,value);files[name]=p.digest(out/name,context)
            per.append({'arm':arm['id'],**counts(diag['words'],mask['mask'],baseline,prediction,mask['reasons'])})
        rows.append({'meeting_id':mid,'raw_identity_sha256':canonical_hash(diag),'arms':per})
        print(mid+' blind arms written',flush=True)
    baseline=[r['arms'][0] for r in rows]
    if (sum(r['raw'] for r in baseline),sum(r['candidates'] for r in baseline),sum(r['normalized_characters'] for r in baseline),sum(r['unsupported'] for r in baseline))!=EXPECTED:raise DataError('strict baseline totals differ')
    anomalies=[x for r in baseline for x in r['source_disjoint']]
    if (len(anomalies),max((x['gap'] for x in anomalies),default=None))!=EXPECTED_ANOMALIES:raise DataError('baseline source anomalies differ')
    if any(r['arms'][-1]['new'] for r in rows):raise DataError('peak-only negative control failed')
    summary={'schema':'meettrace-threshold-blind-v1','freeze':stamp,'protocol':p.PROTOCOL,'meetings':rows,'pooled':pool_counts(rows),'files_sha256':files,
             'all_blind_masks_published':True,'reference_body_accessed':False}
    verify_outputs(out,summary,context);p.output_budget(out);p.publish(out,'blind-summary.json',summary,context,stamp)
    return summary


def load_blind(out,context):
    p.validate(context);summary=p.read(out/'blind-summary.json')
    if set(summary)!={'schema','freeze','protocol','meetings','pooled','files_sha256','all_blind_masks_published','reference_body_accessed'} or summary['schema']!='meettrace-threshold-blind-v1' or summary['protocol']!=__import__('json').loads(__import__('json').dumps(p.PROTOCOL)) or summary['all_blind_masks_published'] is not True or summary['reference_body_accessed'] is not False:raise DataError('blind barrier invalid')
    p.check_freeze(summary['freeze']);verify_outputs(out,summary,context);return summary
