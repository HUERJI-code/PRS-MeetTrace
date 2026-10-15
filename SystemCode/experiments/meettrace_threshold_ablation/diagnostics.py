"""Post-barrier automatic-reference risk proxies, pooled over actual token rows."""
from collections import Counter,defaultdict
import hashlib
import itertools
import numpy as np
from rapidfuzz.distance import Levenshtein
from meettrace_asr.scoring import normalize
from meettrace_data.io import DataError,write_json
from . import protocol as p
from .blind import load_blind,load_input
from .gates import SCORE,source_rows


def reference_tokens(reference):
    events=sorted((w['time']['start_sec'],s['agent'],i,w) for s in reference['speakers'] for i,w in enumerate(s['words']) if w['lexical'])
    tokens=[]
    for event_index,(_,agent,index,event) in enumerate(events):
        for token_index,token in enumerate(normalize(event['text'])):
            tokens.append({'key':[agent,index,token_index],'global_event_index':event_index,'token':token,
                           'start_sec':event['time']['start_sec'],'end_sec':event['time']['end_sec']})
    if len({tuple(t['key']) for t in tokens})!=len(tokens):raise DataError('duplicate reference token key')
    return tokens


def pairing(tokens,words,offset=0):
    hyp=[(token,i+offset) for i,w in enumerate(words) for token in normalize(w['text'])]
    pairs=[];labels=defaultdict(set)
    for op in Levenshtein.opcodes([t['token'] for t in tokens],[t for t,_ in hyp]):
        for _,i in hyp[op.dest_start:op.dest_end]:labels[i].add(op.tag)
        if op.tag=='equal':
            for ref,(_,index) in zip(tokens[op.src_start:op.src_end],hyp[op.dest_start:op.dest_end],strict=True):
                pairs.append({**ref,'word_index':index,'equal_block_tokens':op.src_end-op.src_start})
    return pairs,{i:sorted(v) for i,v in labels.items()}


def scopes(tokens,words,prediction):
    gp,gl=pairing(tokens,words);local=[];labels={};cursor=0
    for source_index,chunk in enumerate(prediction['chunks']):
        a,b=chunk['start_sample']/16000,chunk['end_sample']/16000;n=len(chunk['text'].split())
        selected=[t for t in tokens if a<=(t['start_sec']+t['end_sec'])/2<b]
        pairs,ll=pairing(selected,words[cursor:cursor+n],cursor)
        local.extend({**x,'source_index':source_index} for x in pairs);labels.update(ll);cursor+=n
    if cursor!=len(words):raise DataError('source count mismatch')
    for pairs in (gp,local):
        if len({tuple(x['key']) for x in pairs})!=len(pairs):raise DataError('reference reused within scope')
    return {'global':gp,'native_local':local},{'global':gl,'native_local':labels}


def timing(pairs,details,mid):
    rows=[]
    for pair in pairs:
        d=details[pair['word_index']];a,b=d['candidate_start_sec'],d['candidate_end_sec']
        if a is None:continue
        r,s=pair['start_sec'],pair['end_sec']
        rows.append({**pair,'meeting_id':mid,'word_id':d['word_id'],'start':a,'end':b,
                     'start_error':abs(a-r),'end_error':abs(b-s),'midpoint_error':abs((a+b-r-s)/2),
                     'overlap':min(b,s)>max(a,r),'zero_reference':s<=r})
    return rows


def measures(rows):
    result={'token_pairs':len(rows),'distinct_words':len({(r['meeting_id'],r['word_index']) for r in rows}),
            'overlap':sum(r['overlap'] for r in rows),'zero_reference':sum(r['zero_reference'] for r in rows)}
    for field in ('start_error','end_error','midpoint_error'):
        values=[r[field] for r in rows]
        result[field]={'median':float(np.median(values)) if values else None,
                       'p90':float(np.percentile(values,90)) if values else None,
                       'p95':float(np.percentile(values,95)) if values else None,'max':max(values,default=None),
                       **{f'gt_{str(t).replace(".","_")}':sum(v>t for v in values) for t in (.2,1,2)}}
    return result


def risk_sets(words,pairs,labels,tokens,details,other_pairs,disjoint):
    by=defaultdict(list);other=defaultdict(set);freq=Counter(t['token'] for t in tokens)
    for row in pairs:by[row['word_index']].append(row)
    for row in other_pairs:other[row['word_index']].add(tuple(row['key']))
    result={k:set() for k in ('non_equal','unpaired_unknown','repeated_reference_token','scope_key_disagreement',
                              'reference_overlap','zero_reference','midpoint_gt_1','source_disjoint')}
    event_times={tuple(t['key'][:2]):(t['start_sec'],t['end_sec']) for t in tokens}
    ordered=sorted((a,b,k) for k,(a,b) in event_times.items());overlapping=set();active=[]
    for a,b,k in ordered:
        active=[(end,key) for end,key in active if end>a]
        if b>a and active:
            overlapping.add(k);overlapping.update(key for _,key in active)
        if b>a:active.append((b,k))
    for i,word in enumerate(words):
        rows=by[i]
        if any(tag!='equal' for tag in labels.get(i,[])):result['non_equal'].add(i)
        if not rows:result['unpaired_unknown'].add(i)
        if any(freq[r['token']]>1 for r in rows):result['repeated_reference_token'].add(i)
        if {tuple(r['key']) for r in rows}!=other[i]:result['scope_key_disagreement'].add(i)
        if any(tuple(r['key'][:2]) in overlapping for r in rows):result['reference_overlap'].add(i)
        if any(r['end_sec']<=r['start_sec'] for r in rows):result['zero_reference'].add(i)
        d=details[i]
        if d['candidate_start_sec'] is not None and any(abs((d['candidate_start_sec']+d['candidate_end_sec']-r['start_sec']-r['end_sec'])/2)>1 for r in rows):result['midpoint_gt_1'].add(i)
        if word['word_id'] in disjoint:result['source_disjoint'].add(i)
    return result


def risk_counts(sets,pool):
    selected={k:v&pool for k,v in sets.items()};values=list(selected.values())
    return {'word_denominator':len(pool),'strata':{k:len(v) for k,v in selected.items()},
            'union_any':len(set().union(*values)),'intersection_all':len(set.intersection(*values)) if values else 0,
            'pairwise_intersections':{a+'/'+b:len(selected[a]&selected[b]) for a,b in itertools.combinations(selected,2)}}


def select_cases(all_rows):
    selected={}
    for mid,word_id in p.PROTOCOL['mandatory']:selected[(mid,word_id)]={'mandatory'}
    for layer in p.PROTOCOL['case_strata']:
        eligible=[r for r in all_rows if layer in r['layers']]
        eligible.sort(key=lambda r:hashlib.sha256((p.SEED+'|'+r['meeting_id']+'|'+r['word_id']).encode()).hexdigest())
        for r in eligible[:p.PROTOCOL['cases_per_stratum']]:selected.setdefault((r['meeting_id'],r['word_id']),set()).add(layer)
    return [{'meeting_id':mid,'word_id':word,'layers':sorted(layers)} for (mid,word),layers in sorted(selected.items())]


def diagnose(blind_path,out,context):
    summary=load_blind(blind_path,context)  # strict barrier before ANY reference JSON reader
    stamp=summary['freeze'];out.mkdir(parents=True,exist_ok=False)
    pooled=defaultdict(list);pooled_risk=defaultdict(lambda:defaultdict(set));pools=defaultdict(set)
    meetings=[];case_rows=[];private={};tails=[]
    for mid in p.MEETINGS:
        prediction,timeline,diag,baseline=load_input(mid,context);words=timeline['words'];details=diag['words']
        ref=p.read(p.REPOSITORY/f'Dataset/prepared/ami-selected-v1/{mid}.reference.json')
        if ref['meeting_id']!=mid or ref['split']!='dev' or ref['duration_sec']!=timeline['duration_sec']:raise DataError('reference identity differs')
        tokens=reference_tokens(ref);pairs,labels=scopes(tokens,words,prediction)
        old=p.read(p.REPOSITORY/f'Dataset/runs/ft-alignment/diagnostic-v1/{mid}.ft.lexical-pairs.json')
        if old!=pairs:raise DataError('fixed lexical-pair control differs')
        raw={s:timing(v,details,mid) for s,v in pairs.items()}
        raw_disjoint={r['word_id'] for r in source_rows(prediction,details,[d['candidate_start_sec'] is not None for d in details])}
        risks={s:risk_sets(words,pairs[s],labels[s],tokens,details,pairs['native_local' if s=='global' else 'global'],raw_disjoint) for s in pairs}
        arm_rows=[];masks={}
        for arm in p.ARMS:
            context.check();mask=p.read(blind_path/f'{mid}.{arm["id"]}.mask.json')['mask'];masks[arm['id']]=mask
            sets={'raw':set(range(len(words))),'candidate':{i for i,v in enumerate(mask) if v},
                  'baseline_stable':{i for i,v in enumerate(baseline) if v},'new':{i for i,v in enumerate(mask) if v and not baseline[i]}}
            scoped={}
            for scope,rows in raw.items():
                scoped[scope]={}
                for pool,indices in sets.items():
                    selected=[r for r in rows if r['word_index'] in indices]
                    scoped[scope][pool]={'timing':measures(selected),'risks':risk_counts(risks[scope],indices)}
                    key=(arm['id'],scope,pool);pooled[key].extend(selected)
                    pools[key].update((mid,i) for i in indices)
                    for risk,ids in risks[scope].items():pooled_risk[key][risk].update((mid,i) for i in ids&indices)
                    if pool=='new':tails.extend({'arm':arm['id'],'scope':scope,**r} for r in selected if max(r['start_error'],r['end_error'],r['midpoint_error'])>1)
            arm_rows.append({'arm':arm['id'],'scopes':scoped})
        meetings.append({'meeting_id':mid,'arms':arm_rows})
        global_by=defaultdict(list)
        for row in raw['global']:global_by[row['word_index']].append(row)
        for i,d in enumerate(details):
            rows=global_by[i];layers=[]
            if rows and all(r['midpoint_error']<=.2 for r in rows) and d['reasons'] and set(d['reasons'])<=SCORE:layers.append('equal-midpoint-le0.2-score-reject')
            if i in risks['global']['non_equal']:layers.append('non-equal-word')
            if i in risks['global']['repeated_reference_token']:layers.append('repeated-reference-token')
            if i in risks['global']['midpoint_gt_1']:layers.append('raw-midpoint-gt1')
            if baseline[i]:layers.append('baseline-passed')
            case_rows.append({'meeting_id':mid,'word_id':d['word_id'],'layers':layers})
        private[mid]={'prediction':prediction,'timeline':timeline,'details':details,'tokens':tokens,'pairs':pairs,'raw':raw,'masks':masks}
        write_json(out/f'{mid}.lexical-risk-rows.json',{'pairs':pairs,'labels':labels,'raw':raw})
    selected=select_cases(case_rows)
    from .evidence import cases
    cases(private,selected,out,context)
    write_json(out/'all-new-over1s.json',tails)
    # Every newly released source-disjoint candidate is retained, not sampled.
    disjoint=[]
    for mid,item in private.items():
        base=[not d['reasons'] for d in item['details']]
        for arm,mask in item['masks'].items():
            new=[v and not b for v,b in zip(mask,base,strict=True)]
            disjoint.extend({'meeting_id':mid,'arm':arm,**row} for row in source_rows(item['prediction'],item['details'],new))
    write_json(out/'all-new-source-disjoint.json',disjoint)
    pooled_summary={'/'.join(key):{'timing':measures(rows),'risks':risk_counts(pooled_risk[key],pools[key])} for key,rows in pooled.items()}
    files={path.name:p.digest(path,context) for path in out.iterdir()}
    p.output_budget(out)
    result={'schema':'meettrace-threshold-diagnostic-v1','freeze':stamp,'blind_summary_sha256':p.digest(blind_path/'blind-summary.json',context),
            'meetings':meetings,'pooled':pooled_summary,'cases':selected,'new_over1s_pair_rows':len(tails),
            'new_over2s_pair_rows':sum(max(r['start_error'],r['end_error'],r['midpoint_error'])>2 for r in tails),
            'new_source_disjoint_rows':len(disjoint),'files_sha256':files,'no_subjective_listening':True,
            'risk_proxies_are_manual_false_acceptance':False,'reference_only_after_all_blind_masks':True}
    load_blind(blind_path,context);p.publish(out,'diagnostic-summary.json',result,context,stamp)
    return result
