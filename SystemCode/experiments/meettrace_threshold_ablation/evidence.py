"""Small deterministic cases; exact original PCM, escaped private HTML."""
import html
import json
import math
import wave
from meettrace_data.io import DataError,write_json
from . import protocol as p


def clip(source,destination,start,end,context):
    context.check()
    with wave.open(str(source),'rb') as audio:
        if audio.getparams()[:3]!=(1,2,16000):raise DataError('case input is not original PCM16 mono16k')
        a=max(0,int(math.floor(start*16000)));b=min(audio.getnframes(),int(math.ceil(end*16000)))
        if not 0<=a<b<=audio.getnframes() or b-a>p.PROTOCOL['limits']['clip_seconds']*16000:raise DataError('case PCM bounds/budget invalid')
        audio.setpos(a);raw=audio.readframes(b-a)
    if len(raw)!=(b-a)*2:raise DataError('truncated case PCM')
    with wave.open(str(destination),'wb') as out:out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(raw)
    context.check();return {'file':destination.name,'start_sample':a,'end_sample':b}


def cases(private,selected,out,context):
    result=[];sections=[]
    for selection in selected:
        context.check();mid=selection['meeting_id'];item=private[mid]
        index=next(i for i,d in enumerate(item['details']) if d['word_id']==selection['word_id'])
        detail=item['details'][index];cursor=0
        for source_index,chunk in enumerate(item['prediction']['chunks']):
            count=len(chunk['text'].split())
            if cursor<=index<cursor+count:break
            cursor+=count
        else:raise DataError('case word has no original source')
        source=p.REPOSITORY/f'Dataset/prepared/ami-selected-v1/{mid}.wav';clips=[]
        a,b=chunk['start_sample']/16000,chunk['end_sample']/16000
        prefix=mid+'.'+selection['word_id']
        clips.append(clip(source,out/(prefix+'.source.wav'),a,b,context))
        intervals=[('source',a,b)]
        if detail['candidate_start_sec'] is not None:
            a=max(0,detail['candidate_start_sec']-2);b=min(item['prediction']['duration_sec'],detail['candidate_end_sec']+2)
            clips.append(clip(source,out/(prefix+'.landing.wav'),a,b,context));intervals.append(('landing',a,b))
        matches={scope:[r for r in pairs if r['word_index']==index] for scope,pairs in item['pairs'].items()}
        ref_clips=[]
        for scope,rows in matches.items():
            for j,row in enumerate(rows):
                a=max(0,row['start_sec']-2);b=min(item['prediction']['duration_sec'],row['end_sec']+2)
                if b>a and b-a<=p.PROTOCOL['limits']['clip_seconds']:ref_clips.append(clip(source,out/(prefix+f'.{scope}-ref-{j}.wav'),a,b,context))
        context_refs={name:[t for t in item['tokens'] if t['start_sec']<b and t['end_sec']>a] for name,a,b in intervals}
        greedy=p.read(p.REPOSITORY/f'Dataset/runs/ft-alignment/diagnostic-v1/{mid}.greedy.json')
        # Original greedy artifact is a list of words, not independent gold.
        if not isinstance(greedy,list):raise DataError('greedy control structure differs')
        contexts={name:[g for g in greedy if g['start_sec']<b and g['end_sec']>a] for name,a,b in intervals}
        row={**selection,'source_index':source_index,'detail':detail,'source_chunk':chunk,
             'source_complete_raw_chain':item['details'][cursor:cursor+count],'matches':matches,
             'reference_contexts':context_refs,'same_model_greedy_contexts':contexts,
             'arms':{arm:mask[index] for arm,mask in item['masks'].items()},'pcm':clips+ref_clips}
        result.append(row)
        audio=''.join(f'<p>{html.escape(c["file"])} <audio controls src="{html.escape(c["file"],quote=True)}"></audio></p>' for c in clips+ref_clips)
        sections.append('<section><h2>'+html.escape(prefix)+'</h2>'+audio+'<pre>'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre></section>')
    write_json(out/'fixed-cases.json',result)
    (out/'fixed-cases.html').write_text('<!doctype html><meta charset="utf-8"><title>Automatic threshold risk review</title><p>No subjective listening; greedy and reference are controls/proxies.</p>'+''.join(sections),encoding='utf8',newline='\n')
