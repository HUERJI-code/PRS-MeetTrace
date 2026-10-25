"""Reference-free finite phrase guard. Frozen word and token guards."""
import hashlib
import re
import unicodedata

POLICY = dict(schema='phrase-control-v4-draft1', periods=list(range(1,9)), min_cycles=8,
              min_phrase_words=24, same_word=20, attempts=['native-beam5','off-beam1','split15-off-beam1'],
              primary_watchdog=False, fallback_watchdog="off-beam1-only", max_fallback_outer_invocations=4, max_native_seek_calls=8,
              reference_access=False, failure='preserve-primary-unresolved')


def words(text):
    text=unicodedata.normalize('NFKD',text).casefold().replace('\u2019',"'")
    text=''.join(c for c in text if not unicodedata.combining(c))
    text=re.sub(r"(?<=[a-z0-9])'(?=[a-z0-9])",'',text)
    return re.sub('[^a-z0-9]',' ',text).split()


def periodic(text):
    w=words(text)
    for start in range(len(w)):
        for p in POLICY['periods']:
            minimum=20 if p==1 else max(24,p*8)
            if start+minimum>len(w):continue
            end=start+p
            while end<len(w) and w[end]==w[start+(end-start)%p]:end+=1
            if end-start>=minimum:
                return dict(start_word=start,end_word=end,period=p,phrase=w[start:start+p],word_count=end-start)
    return None


def analyze(generation,decode_ids,require_calls=False):
    problems=[]
    if require_calls and not generation['raw_generation_calls']:return [dict(reason='missing-natural-call-evidence')]
    for i,c in enumerate(generation['raw_generation_calls']):
        repeat=periodic(decode_ids(c['raw_token_ids']))
        if repeat or not c['ended_with_eos'] or c['possible_token_cap']:
            problems.append(dict(call_index=i,periodic=repeat,no_eos=not c['ended_with_eos'],cap=c['possible_token_cap']))
    return problems


class WatchdogAbort(Exception):
    def __init__(self, rows, reason):
        super().__init__('phrase watchdog')
        self.rows=rows;self.reason=reason
