"""Frozen text scoring. Deliberately simple alternative to Whisper normalizer."""
import re
import unicodedata
from rapidfuzz.distance import Levenshtein

POLICY = ('english-ascii-v1: NFKD; remove combining marks; casefold; remove ASCII '
          'apostrophes inside words; replace every other non a-z/0-9 character with '
          'space; split whitespace. No number expansion, contraction expansion or '
          'filler removal. Same mapping on reference and hypothesis.')


def normalize(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    text = text.casefold().replace('\u2019', "'")
    text = re.sub(r"(?<=[a-z0-9])'(?=[a-z0-9])", '', text)
    return re.sub('[^a-z0-9]+', ' ', text).split()


def score(reference, hypothesis):
    ref, hyp = normalize(reference), normalize(hypothesis)
    edits = Levenshtein.editops(ref, hyp)
    counts = {'substitutions': 0, 'deletions': 0, 'insertions': 0}
    names = {'replace': 'substitutions', 'delete': 'deletions', 'insert': 'insertions'}
    for edit in edits:
        counts[names[edit.tag]] += 1
    return finalize({**counts, 'reference_words': len(ref), 'hypothesis_words': len(hyp)})


def finalize(counts):
    errors = sum(counts[n] for n in ('substitutions', 'deletions', 'insertions'))
    # WER is undefined for an empty reference; retain insertion count, never divide by 1.
    return {**counts, 'errors': errors,
            'wer': errors / counts['reference_words'] if counts['reference_words'] else None}


def aggregate(scores):
    return finalize({k: sum(s[k] for s in scores) for k in
                     ('substitutions', 'deletions', 'insertions', 'reference_words', 'hypothesis_words')})


def reference_text(reference):
    events = [(w['time']['start_sec'], speaker['agent'], index, w['text'])
              for speaker in reference['speakers']
              for index, w in enumerate(speaker['words']) if w['lexical']]
    return ' '.join(e[3] for e in sorted(events, key=lambda e: e[:3]))
