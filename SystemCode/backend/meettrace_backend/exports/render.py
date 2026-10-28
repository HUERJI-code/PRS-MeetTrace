"""Exports are pure functions of immutable result history.

New IDs include the readable-v1 layout plus format and revisions. Legacy IDs retain their
original full rendering. Results are insert-only per revision, so each layout-specific URL
is immutable without storing files. A later transcript does not break an earlier link.
"""
import json
import re
from meettrace_contracts import ExportDocument, ExportRequest, ExportResult, validate_export
from ..api_errors import ApiError
from ..persistence import Missing

MEDIA_TYPES = {'json': 'application/json', 'txt': 'text/plain; charset=utf-8'}
# Canonical form only: no leading zeros, so each export has exactly one URL.
EXPORT_ID = re.compile(r'(json|txt)-t([1-9][0-9]{0,17})(?:-s([1-9][0-9]{0,17}))?')


def export_id(format, transcript_revision, summary_revision):
    return f'{format}-t{transcript_revision}' + ('' if summary_revision is None else f'-s{summary_revision}')


def parse_export_id(value):
    """(format, transcript_revision, summary_revision) or None for anything non-canonical."""
    match = EXPORT_ID.fullmatch(value)
    if match is None:
        return None
    return match[1], int(match[2]), None if match[3] is None else int(match[3])


def filename(meeting_id, format, transcript_revision, summary_revision):
    # Built from the validated ID pattern only: titles may hold characters unsafe in headers.
    return f'meettrace-{meeting_id}-{export_id(format, transcript_revision, summary_revision)}.{format}'


def select_export(repository, meeting_id, request: ExportRequest) -> ExportResult:
    """Check that the requested revisions are the current, completed results and name their export."""
    with repository.db.read() as c:
        status = repository._status(c, meeting_id)
        current_t = repository._current(c, meeting_id, 'transcript')
        current_s = repository._current(c, meeting_id, 'summary')
    if current_t is None:
        raise ApiError(409, 'result_not_ready')
    if request.transcript_revision != current_t:
        raise ApiError(409, 'version_conflict')
    if request.summary_revision is not None:
        if current_s is None:
            # An outdated summary is a version problem; one never produced is not ready yet.
            raise ApiError(409, 'version_conflict' if status.summary_status == 'stale' else 'result_not_ready')
        if request.summary_revision != current_s:
            raise ApiError(409, 'version_conflict')
    return ExportResult(meeting_id=meeting_id, transcript_revision=request.transcript_revision,
                        summary_revision=request.summary_revision, format=request.format,
                        download_url=f'/api/v1/meetings/{meeting_id}/exports/'
                                     + 'readable-v1-' + export_id(request.format, request.transcript_revision, request.summary_revision))


def load_export(repository, meeting_id, value):
    """(body bytes, media type, filename) for an issued export; ApiError 404 when it cannot exist."""
    readable = value.startswith('readable-v1-')
    parsed = parse_export_id(value.removeprefix('readable-v1-') if readable else value)
    if parsed is None:
        raise ApiError(404, 'meeting_not_found')
    format, transcript_revision, summary_revision = parsed
    with repository.db.read() as c:
        audio = repository._audio(c, meeting_id)
        try:
            transcript = repository._result(c, meeting_id, 'transcript', transcript_revision)
            summary = None if summary_revision is None else repository._result(c, meeting_id, 'summary', summary_revision)
        except Missing:
            raise ApiError(404, 'meeting_not_found') from None
    if audio is None or transcript is None:
        raise ApiError(404, 'meeting_not_found')
    result = ExportResult(meeting_id=meeting_id, transcript_revision=transcript_revision,
                          summary_revision=summary_revision, format=format,
                          download_url=f'/api/v1/meetings/{meeting_id}/exports/{value}')
    try:
        # A summary written for another transcript revision never pairs with this one.
        validate_export(transcript, summary, result)
    except ValueError:
        raise ApiError(404, 'meeting_not_found') from None
    document = ExportDocument(meeting_id=meeting_id, transcript_revision=transcript_revision,
                              summary_revision=summary_revision, is_demo=audio.is_demo,
                              transcript=transcript, summary=summary)
    body = render_readable(document, format) if readable else render(document, audio, format)
    name = f'meettrace-readable.{format}' if readable else filename(meeting_id, format, transcript_revision, summary_revision)
    return body, MEDIA_TYPES[format], name


def readable_document(document):
    """Project validated results into dialogue and summary without technical metadata."""
    labels = {speaker.speaker_id: speaker.label for speaker in document.transcript.speakers}
    turns = []
    previous = None
    for segment in document.transcript.segments:
        known = segment.speaker_id is not None and segment.speaker_id in labels
        if known and previous == segment.speaker_id and turns:
            turns[-1]['text'] += ' ' + segment.text
        else:
            turns.append({'speaker': labels.get(segment.speaker_id, 'Unknown speaker'), 'text': segment.text})
        previous = segment.speaker_id if known else None
    summary = document.summary
    content = {'transcript': turns, 'summary': None if summary is None else {
        'key_points': [item.text for item in summary.key_points],
        'decisions': [item.text for item in summary.decisions],
        'action_items': [dict(text=item.text, **{key: getattr(item, key) for key in ('owner', 'due_date')
                                               if getattr(item, key, None)}) for item in summary.action_items],
    }}
    if document.is_demo:
        content['notice'] = 'MOCK DATA: generated by the explicit demo pipeline, not recognized from speech.'
    return content


def render_readable(document, format):
    content = readable_document(document)
    if format == 'json':
        return (json.dumps(content, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    lines = [content['notice'], ''] if 'notice' in content else []
    lines += ['== Transcript ==', '']
    if not content['transcript']:
        lines.append('No speech was transcribed.')
    for turn in content['transcript']:
        lines += [f"{turn['speaker']}: {turn['text']}", '']
    if content['summary'] is not None:
        for key, title in (('key_points', 'Key points'), ('decisions', 'Decisions'), ('action_items', 'Action items')):
            lines += ['', f'== {title} ==', '']
            items = content['summary'][key]
            if not items:
                lines.append('None.')
            for number, item in enumerate(items, 1):
                lines.append(f"{number}. {item if isinstance(item, str) else item['text']}")
                if isinstance(item, dict):
                    details = [f'{label}: {item[field]}' for field, label in (('owner', 'Owner'), ('due_date', 'Due'))
                               if field in item]
                    if details:
                        lines.append('   ' + ' · '.join(details))
    return ('\n'.join(lines).rstrip() + '\n').encode('utf-8')


def render(document, audio, format):
    if format == 'json':
        return (document.model_dump_json(indent=2) + '\n').encode('utf-8')
    return render_text(document, audio).encode('utf-8')


def clock(seconds):
    """Original-recording seconds as h:mm:ss.cc; centiseconds keep segment boundaries distinct."""
    centis = round(seconds * 100)
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    return f'{hours}:{minutes:02d}:{rest // 100:02d}.{rest % 100:02d}'


def flags(segment):
    names = []
    if segment.needs_review:
        names.append('check speaker')
    elif segment.uncertain:
        names.append('uncertain speaker')
    if segment.overlap:
        names.append('overlap')
    if segment.alignment_status == 'failed':
        names.append('no timing')
    return names


def render_text(document, audio):
    """Readable export with the same revisions, content and segment IDs as the JSON document."""
    transcript, summary = document.transcript, document.summary
    labels = {speaker.speaker_id: speaker.label for speaker in transcript.speakers}
    segments = {segment.segment_id: segment for segment in transcript.segments}
    lines = ['MeetTrace export', '']
    if document.is_demo:
        lines += ['MOCK DATA: generated by the explicit demo pipeline, not recognized from speech.', '']
    lines += [
        f'Title: {audio.title}',
        f'Meeting ID: {document.meeting_id}',
        f'Recording: {audio.original_filename} ({clock(audio.duration_sec)})',
        f'Transcript revision: {document.transcript_revision} ({transcript.model_version})',
        'Summary: ' + ('not included' if summary is None
                       else f'revision {document.summary_revision} ({summary.model_version})'),
        'Times are seconds from the start of the original recording.',
        '', '== Transcript ==', '',
    ]
    if not transcript.segments:
        lines.append('No speech was transcribed.')
    for segment in transcript.segments:
        when = ('no timing' if segment.start_sec is None
                else f'{clock(segment.start_sec)} - {clock(segment.end_sec)}')
        speaker = labels.get(segment.speaker_id, 'Unknown speaker')
        marks = flags(segment)
        lines.append(f'[{when}] {speaker} ({segment.segment_id})' + (f' [{", ".join(marks)}]' if marks else ''))
        lines.append(f'  {segment.text}')
    if summary is not None:
        def source(segment_id):
            segment = segments[segment_id]
            when = 'no timing' if segment.start_sec is None else clock(segment.start_sec)
            return f'{segment_id} ({labels.get(segment.speaker_id, "Unknown speaker")}, {when})'

        for title, items in (('Key points', summary.key_points), ('Decisions', summary.decisions),
                             ('Action items', summary.action_items)):
            lines += ['', f'== {title} ==', '']
            if not items:
                lines.append('None.')
            for number, item in enumerate(items, 1):
                lines.append(f'{number}. {item.text}')
                # Unknown owners and due dates stay empty rather than being filled in.
                details = []
                if getattr(item, 'owner', None):
                    details.append(f'Owner: {item.owner}')
                if getattr(item, 'due_date', None):
                    details.append(f'Due: {item.due_date}')
                if details:
                    lines.append('   ' + ' · '.join(details))
                lines.append('   Sources: ' + '; '.join(source(ref) for ref in item.source_segment_ids))
    return '\n'.join(lines) + '\n'
