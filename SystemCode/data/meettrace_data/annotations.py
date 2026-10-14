"""NXT references with original IDs, event types, times and source provenance."""
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from .io import DataError, secure_path

NITE = 'http://nite.sourceforge.net/'
ID = '{' + NITE + '}id'
HREF = re.compile(r'([^/#\\]+\.xml)#id\(([^()]+)\)(?:\.\.id\(([^()]+)\))?\Z')


def tag(element):
    return element.tag.rsplit('}', 1)[-1]


def xml(path):
    path = secure_path(path)
    if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
        raise DataError('XML size or symlink rejected')
    data = path.read_bytes()
    if b'\x00' in data or re.search(br'<!\s*(DOCTYPE|ENTITY)', data, re.I):
        raise DataError('XML entities/DTD/unsupported encoding rejected')
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise DataError('malformed annotation XML') from exc
    ids = set()
    for element in root.iter():
        ident = element.get(ID)
        if ident is not None:
            if not ident or ident in ids:
                raise DataError('empty or duplicate NXT ID')
            ids.add(ident)
    return root


def required_id(element):
    ident = element.get(ID)
    if not ident:
        raise DataError('missing NXT ID')
    return ident


def interval(element, start, end, duration, *, optional=False):
    raw = (element.get(start), element.get(end))
    if optional and raw == (None, None):
        return None
    if None in raw:
        raise DataError('missing or partial annotation time')
    try:
        a, b = map(float, raw)
    except ValueError:
        raise DataError('invalid annotation time') from None
    if not all(map(math.isfinite, (a, b))) or not 0 <= a <= b <= duration:
        raise DataError('annotation time reversed, nonfinite or outside audio')
    return {'start_sec': a, 'end_sec': b}


def read_resources(path):
    root = xml(path)
    if root.tag != '{' + NITE + '}root' or required_id(root) != 'meet.00':
        raise DataError('unexpected corpusResources meeting root')
    result = {}
    for meeting in root:
        if tag(meeting) != 'meeting':
            raise DataError('unexpected resource element')
        required_id(meeting)
        mid = meeting.get('observation')
        if not mid or mid in result:
            raise DataError('missing/duplicate meeting observation')
        visibility, seen = meeting.get('visibility'), meeting.get('seen_type')
        if visibility == 'unseen':
            split = 'test'
        elif visibility == 'seen' and seen in ('training', 'development'):
            split = {'training': 'train', 'development': 'dev'}[seen]
        else:
            # Unselected resources can carry no benchmark assignment.
            split = None
        participants, channels = {}, {}
        for speaker in meeting:
            if tag(speaker) != 'speaker':
                raise DataError('unexpected participant resource')
            required_id(speaker)
            agent, physical = speaker.get('nxt_agent'), speaker.get('global_name')
            if not agent or not physical or agent in participants:
                raise DataError('missing/duplicate participant mapping')
            participants[agent] = physical
            channels[agent] = speaker.get('channel')
        result[mid] = {'split': split, 'type': meeting.get('type'), 'participants': participants,
                       'headset_channels_for_reference_validation_only': channels,
                       'reported_duration_sec': meeting.get('duration')}
    return result


def read_words(path, duration):
    root = xml(path)
    stem = Path(path).name.removesuffix('.words.xml')
    if root.tag != '{' + NITE + '}root' or required_id(root) != stem + '.words':
        raise DataError('word root does not match meeting/agent filename')
    result = []
    for element in root:
        kind = tag(element)
        if kind not in ('w', 'nonword', 'vocalsound', 'disfmarker', 'gap', 'transformerror'):
            raise DataError(f'unsupported word-layer event: {kind}')
        ident = required_id(element)
        if not re.fullmatch(re.escape(stem) + r'\.words\d+', ident):
            raise DataError('word ID does not match meeting/agent')
        punctuation = element.get('punc') == 'true'
        if element.get('punc') not in (None, 'true', 'false'):
            raise DataError('invalid punctuation marker')
        lexical = kind == 'w' and not punctuation
        raw_time = {'starttime': element.get('starttime'), 'endtime': element.get('endtime')}
        try:
            timing = interval(element, 'starttime', 'endtime', duration, optional=not lexical)
            validity = 'valid' if timing else 'not_supplied'
            invalid_reason = None
        except DataError as exc:
            if lexical:
                raise
            # Published nonlexical event defects are retained and audited, never
            # repaired or promoted to usable speech intervals.
            timing, validity, invalid_reason = None, 'invalid_excluded', str(exc)
        if lexical and timing['start_sec'] == timing['end_sec']:
            raise DataError('zero-duration lexical word')
        text = ''.join(element.itertext()).strip()
        if lexical and not text:
            raise DataError('empty lexical word')
        result.append({'id': ident, 'kind': 'punctuation' if punctuation else kind,
                       'text': text, 'lexical': lexical, 'time': timing,
                       'source_raw_time': raw_time, 'time_validity': validity,
                       'invalid_time_reason': invalid_reason,
                       'attributes': {k: v for k, v in element.attrib.items() if k != ID},
                       'provenance': {'file': 'words/' + Path(path).name, 'nxt_id': ident,
                                      'timing': 'upstream_invalid_time_excluded' if validity == 'invalid_excluded'
                                                else 'upstream_forced_alignment' if timing else 'not_supplied'}})
    if not result:
        raise DataError('empty word layer')
    return result


def resolve_href(href, filename, words):
    match = HREF.fullmatch(href or '')
    if match is None or match[1] != filename:
        raise DataError('bad NXT href or unexpected referenced file')
    index = {w['id']: i for i, w in enumerate(words)}
    if len(index) != len(words):
        raise DataError('duplicate referenced word IDs')
    first, last = match[2], match[3] or match[2]
    if first not in index or last not in index or index[first] > index[last]:
        raise DataError('missing/reversed NXT href ID range')
    return words[index[first]:index[last] + 1]


def read_segments(path, words, duration, expected_channel):
    root = xml(path)
    stem = Path(path).name.removesuffix('.segments.xml')
    mid = stem.rsplit('.', 1)[0]
    if root.tag != '{' + NITE + '}root' or required_id(root) != stem + '.segs':
        raise DataError('segment root does not match meeting/agent filename')
    result, coverage = [], set()
    word_filename = Path(path).name.replace('.segments.xml', '.words.xml')
    for element in root:
        if tag(element) != 'segment':
            raise DataError('unexpected segment element')
        ident = required_id(element)
        if not re.fullmatch(re.escape(mid) + r'\.sync\.\d+', ident):
            raise DataError('segment ID does not match meeting')
        if element.get('channel') != expected_channel:
            raise DataError('segment/reference agent-channel mapping mismatch')
        linked = []
        for child in element:
            if child.tag != '{' + NITE + '}child':
                raise DataError('unexpected NXT segment child')
            linked.extend(resolve_href(child.get('href'), word_filename, words))
        if not linked:
            raise DataError('segment has no reference events')
        contains_lexical = any(w['lexical'] for w in linked)
        raw_time = {'transcriber_start': element.get('transcriber_start'),
                    'transcriber_end': element.get('transcriber_end')}
        try:
            timing = interval(element, 'transcriber_start', 'transcriber_end', duration)
            if timing['start_sec'] == timing['end_sec']:
                raise DataError('zero-duration transcription segment')
            validity, invalid_reason = 'valid', None
        except DataError as exc:
            if contains_lexical:
                raise
            timing = {'start_sec': None, 'end_sec': None}
            validity, invalid_reason = 'invalid_excluded', str(exc)
        ids = [w['id'] for w in linked]
        if len(set(ids)) != len(ids) or coverage.intersection(ids):
            raise DataError('duplicate word reference across segments')
        coverage.update(ids)
        result.append({'id': ident, **timing, 'word_ids': ids,
                       'contains_lexical_speech': contains_lexical,
                       'source_raw_time': raw_time, 'time_validity': validity,
                       'invalid_time_reason': invalid_reason,
                       'text': ' '.join(w['text'] for w in linked if w['lexical']),
                       'provenance': {'file': 'segments/' + Path(path).name, 'nxt_id': ident,
                                      'timing': 'energy_presegment_manually_adjusted_transcription_segment'}})
    if coverage != {w['id'] for w in words}:
        raise DataError('unlinked events in word layer')
    return result


def union_intervals(intervals):
    """Reference union only. Speaker intervals remain separate, preserving overlap."""
    result = []
    for start, end in sorted((i['start_sec'], i['end_sec']) for i in intervals):
        if end <= start:
            continue
        if result and start <= result[-1]['end_sec']:
            result[-1]['end_sec'] = max(end, result[-1]['end_sec'])
        else:
            result.append({'start_sec': start, 'end_sec': end})
    return result


def read_meeting(annotation_root, meeting_id, metadata, duration):
    annotation_root = Path(annotation_root)
    speakers = []
    for agent in sorted(metadata['participants']):
        stem = f'{meeting_id}.{agent}'
        words = read_words(annotation_root / 'words' / (stem + '.words.xml'), duration)
        segments = read_segments(annotation_root / 'segments' / (stem + '.segments.xml'), words, duration,
                                 metadata['headset_channels_for_reference_validation_only'][agent])
        speakers.append({'agent': agent, 'physical_participant_id': metadata['participants'][agent],
                         'words': words, 'segments': segments,
                         'speaker_reference_intervals': [
                             {k: segment[k] for k in ('id', 'start_sec', 'end_sec', 'provenance')}
                             for segment in segments if segment['contains_lexical_speech']]})
    intervals = [i for speaker in speakers for i in speaker['speaker_reference_intervals']]
    return {'meeting_id': meeting_id, 'timeline': 'original_recording', 'speakers': speakers,
            'vad_reference_union': union_intervals(intervals),
            'reference_policy': 'lexical-containing transcriber segments; includes within-segment silence; excludes nonlexical-only segments; not exact phonetic boundaries or model output'}
