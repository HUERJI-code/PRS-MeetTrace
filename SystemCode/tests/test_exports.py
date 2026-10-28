"""Export selection, immutable downloads and the JSON/text converters."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.exports import parse_export_id, render_text
from meettrace_backend.exports.render import clock
from meettrace_backend.settings import RuntimeSettings
from meettrace_contracts import AudioRecord, ExportDocument, ExportResult, ErrorResponse
from meettrace_contracts.examples import examples


@pytest.fixture
def app(tmp_path):
    return create_app(RuntimeSettings(database_path=tmp_path / 'db.sqlite3', storage_path=tmp_path / 'meetings'),
                      _audio_enabled=False)


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


def meeting(client, app, scenario='normal'):
    """An uploaded meeting carrying the contract example results for `scenario`."""
    mid = client.post('/api/v1/meetings', files={'file': ('sync.wav', b'0123456789', 'audio/wav')},
                      data={'title': 'Weekly sync'}).json()['meeting_id']
    repo = app.state.repository
    template = examples()[scenario]
    audio = template.audio.model_dump()
    audio.update(meeting_id=mid, title='Weekly sync', original_filename='sync.wav', format='wav', upload_bytes=10,
                 audio_url=f'/api/v1/meetings/{mid}/audio')
    repo.save_audio(AudioRecord.model_validate(audio))
    if template.transcript is not None:
        transcript = type(template.transcript).model_validate(dict(template.transcript.model_dump(), meeting_id=mid))
        repo.save_result('transcript', transcript, expected_transcript=None, expected_summary=None)
    if template.summary is not None:
        summary = type(template.summary).model_validate(dict(template.summary.model_dump(), meeting_id=mid))
        repo.save_result('summary', summary, expected_transcript=1, expected_summary=None)
    else:
        processing = type(template.processing).model_validate(dict(template.processing.model_dump(), meeting_id=mid))
        repo.save_status(processing, expected_transcript=1 if template.transcript else None, expected_summary=None)
    return mid


def replace_transcript(app, mid):
    """Publish transcript revision 2; the revision-1 summary becomes stale history."""
    repo = app.state.repository
    first = repo.get_result(mid, 'transcript')
    second = first.model_dump()
    second.update(transcript_revision=2, model_version='merge-v2')
    repo.save_result('transcript', type(first).model_validate(second), expected_transcript=1, expected_summary=1)


def export(client, mid, query):
    return client.get(f'/api/v1/meetings/{mid}/export?{query}')


def code(response):
    return ErrorResponse.model_validate_json(response.content).code


def test_json_export_is_an_immutable_validated_document(client, app):
    mid = meeting(client, app)
    response = export(client, mid, 'format=json&transcript_revision=1&summary_revision=1')
    assert response.status_code == 200
    result = ExportResult.model_validate_json(response.content)
    assert (result.transcript_revision, result.summary_revision, result.format) == (1, 1, 'json')
    assert result.download_url == f'/api/v1/meetings/{mid}/exports/readable-v1-json-t1-s1'
    download = client.get(result.download_url.replace('readable-v1-', ''))
    assert download.status_code == 200 and download.headers['content-type'] == 'application/json'
    assert download.headers['content-disposition'] == f'attachment; filename="meettrace-{mid}-json-t1-s1.json"'
    document = ExportDocument.model_validate_json(download.content)
    assert document.is_demo and document.summary is not None
    assert document.transcript == app.state.repository.get_result(mid, 'transcript')
    assert client.get(result.download_url.replace('readable-v1-', '')).content == download.content


def test_text_export_keeps_revisions_content_and_segment_ids(client, app):
    mid = meeting(client, app)
    url = f'/api/v1/meetings/{mid}/exports/txt-t1-s1'
    download = client.get(url)
    assert download.headers['content-type'] == 'text/plain; charset=utf-8'
    text = download.text
    transcript = app.state.repository.get_result(mid, 'transcript')
    summary = app.state.repository.get_result(mid, 'summary')
    assert text.startswith('MeetTrace export\n\nMOCK DATA:')
    assert f'Transcript revision: 1 ({transcript.model_version})' in text
    assert f'Summary: revision 1 ({summary.model_version})' in text
    for segment in transcript.segments:
        assert segment.segment_id in text and segment.text in text
    untimed = next(s for s in transcript.segments if s.alignment_status == 'failed')
    assert f'[no timing] Unknown speaker ({untimed.segment_id}) [check speaker, no timing]' in text
    assert '== Action items ==' in text and 'Owner:' not in text and 'Due:' not in text
    for item in summary.key_points + summary.decisions + summary.action_items:
        assert item.text in text
    assert 'Sources: ' in text


def test_transcript_only_export_never_attaches_a_summary(client, app):
    mid = meeting(client, app)
    result = export(client, mid, 'format=txt&transcript_revision=1').json()
    assert result['summary_revision'] is None and result['download_url'].endswith('/exports/readable-v1-txt-t1')
    text = client.get(result['download_url']).text
    assert '== Key points ==' not in text and 'Transcript revision' not in text
    document = client.get(f'/api/v1/meetings/{mid}/exports/json-t1').json()
    assert document['summary'] is None and document['summary_revision'] is None
    readable = export(client, mid, 'format=json&transcript_revision=1').json()
    content = client.get(readable['download_url']).json()
    assert content['summary'] is None and 'summary_revision' not in content


def test_failed_summary_exports_transcript_only(client, app):
    mid = meeting(client, app, 'summary_failed')
    response = export(client, mid, 'format=json&transcript_revision=1&summary_revision=1')
    assert response.status_code == 409 and code(response) == 'result_not_ready'
    assert export(client, mid, 'format=json&transcript_revision=1').status_code == 200


def test_new_transcript_conflicts_but_issued_links_stay_valid(client, app):
    mid = meeting(client, app)
    before = client.get(f'/api/v1/meetings/{mid}/exports/txt-t1-s1')
    replace_transcript(app, mid)
    response = export(client, mid, 'format=txt&transcript_revision=1')
    assert response.status_code == 409 and code(response) == 'version_conflict'
    response = export(client, mid, 'format=txt&transcript_revision=2&summary_revision=1')
    assert response.status_code == 409 and code(response) == 'version_conflict'
    assert export(client, mid, 'format=txt&transcript_revision=2').status_code == 200
    # The old URL still names immutable history and returns the same bytes.
    assert client.get(f'/api/v1/meetings/{mid}/exports/txt-t1-s1').content == before.content
    # A summary written for revision 1 can never be paired with revision 2.
    response = client.get(f'/api/v1/meetings/{mid}/exports/txt-t2-s1')
    assert response.status_code == 404 and code(response) == 'meeting_not_found'


def test_meeting_without_transcript_is_not_ready(client, app):
    mid = meeting(client, app, 'processing_failed')
    response = export(client, mid, 'format=json&transcript_revision=1')
    assert response.status_code == 409 and code(response) == 'result_not_ready'


def test_silent_meeting_exports_empty_sections(client, app):
    mid = meeting(client, app, 'silence')
    text = client.get(export(client, mid, 'format=txt&transcript_revision=1&summary_revision=1').json()['download_url']).text
    assert 'No speech was transcribed.' in text and text.count('None.') == 3


@pytest.mark.parametrize('query', [
    'transcript_revision=1', 'format=pdf&transcript_revision=1', 'format=json',
    'format=json&transcript_revision=0', 'format=json&transcript_revision=01', 'format=json&transcript_revision=1.0',
    'format=json&transcript_revision=-1', 'format=json&transcript_revision=1&summary_revision=',
    'format=json&transcript_revision=1&summary_revision=null', 'format=json&transcript_revision=1&extra=1',
    'format=json&format=txt&transcript_revision=1', 'format=JSON&transcript_revision=1',
    'format=json&transcript_revision=' + '9' * 19,
])
def test_export_query_is_strict(client, app, query):
    mid = meeting(client, app)
    response = export(client, mid, query)
    assert response.status_code == 422 and code(response) == 'invalid_request'


@pytest.mark.parametrize('export_id', ['json-t01', 'json-t1-s0', 'xml-t1', 'json-t9', 'json-t1-s9', 'json_t1', 'JSON-t1',
                                     'readable-v1-json-t01', 'readable-v2-json-t1', 'readable-v1-readable-v1-json-t1'])
def test_unknown_or_non_canonical_downloads_are_not_found(client, app, export_id):
    mid = meeting(client, app)
    response = client.get(f'/api/v1/meetings/{mid}/exports/{export_id}')
    assert response.status_code == 404 and code(response) == 'meeting_not_found'


def test_unknown_meeting_is_not_found(client):
    assert code(export(client, 'mt_missing', 'format=json&transcript_revision=1')) == 'meeting_not_found'
    assert client.get('/api/v1/meetings/mt_missing/exports/json-t1').status_code == 404


def test_download_rejects_query_parameters(client, app):
    mid = meeting(client, app)
    response = client.get(f'/api/v1/meetings/{mid}/exports/json-t1?x=1')
    assert response.status_code == 422 and code(response) == 'invalid_request'


def test_export_id_round_trip():
    assert parse_export_id('json-t12-s3') == ('json', 12, 3)
    assert parse_export_id('txt-t1') == ('txt', 1, None)
    assert parse_export_id('txt-t1-') is None


def test_text_lists_owner_due_date_flags_and_times():
    template = examples()['normal']
    transcript = template.transcript.model_dump()
    # The contract requires review for overlapping speech.
    transcript['segments'][0].update(overlap=True, needs_review=True)
    summary = template.summary.model_dump()
    summary['action_items'][0].update(owner='Speaker 1', due_date='Friday')
    document = ExportDocument(meeting_id=template.audio.meeting_id, transcript_revision=1, summary_revision=1,
                              is_demo=False, transcript=transcript, summary=summary)
    text = render_text(document, template.audio)
    assert 'MOCK DATA' not in text
    assert '[check speaker, overlap]' in text
    assert 'Owner: Speaker 1 · Due: Friday' in text


def test_clock_formats_original_recording_seconds():
    assert clock(0) == '0:00:00.00'
    assert clock(61.234) == '0:01:01.23'
    assert clock(3661.999) == '1:01:02.00'


def test_openapi_documents_both_export_routes(client):
    paths = client.get('/openapi.json').json()['paths']
    query = {p['name']: p['required'] for p in paths['/api/v1/meetings/{meeting_id}/export']['get']['parameters']
             if p['in'] == 'query'}
    assert query == {'format': True, 'transcript_revision': True, 'summary_revision': False}
    download = paths['/api/v1/meetings/{meeting_id}/exports/{export_id}']['get']['responses']['200']
    assert 'anyOf' in download['content']['application/json']['schema']
    assert 'text/plain' in download['content'] and 'Content-Disposition' in download['headers']


def test_repository_root_has_no_export_files(client, app, tmp_path):
    mid = meeting(client, app)
    before = sorted(Path(tmp_path).rglob('*'))
    client.get(export(client, mid, 'format=json&transcript_revision=1').json()['download_url'])
    assert sorted(Path(tmp_path).rglob('*')) == before


@pytest.mark.parametrize('format', ['json', 'txt'])
def test_readable_download_has_only_dialogue_and_complete_summary(client, app, format):
    mid = meeting(client, app)
    result = export(client, mid, f'format={format}&transcript_revision=1&summary_revision=1').json()
    assert '/exports/readable-v1-' in result['download_url']
    response = client.get(result['download_url'])
    assert response.status_code == 200
    assert response.headers['content-disposition'] == f'attachment; filename="meettrace-readable.{format}"'
    assert 'MOCK DATA' in response.text
    for forbidden in ('start_sec', 'end_sec', 'segment_id', 'source_segment_ids', 'model_version',
                      'schema_version', 'transcript_revision', 'summary_revision', 'Sources:', 'Times are'):
        assert forbidden not in response.text
    summary = app.state.repository.get_result(mid, 'summary')
    for item in summary.key_points + summary.decisions + summary.action_items:
        assert item.text in response.text
    if format == 'json':
        content = response.json()
        assert set(content) == {'transcript', 'summary', 'notice'}
        assert all(set(turn) == {'speaker', 'text'} for turn in content['transcript'])
        assert set(content['summary']) == {'key_points', 'decisions', 'action_items'}
        from pydantic import TypeAdapter
        from meettrace_backend.meetings import ReadableExportDocument
        assert isinstance(TypeAdapter(ExportDocument | ReadableExportDocument).validate_python(content),
                          ReadableExportDocument)
        schema = client.get('/openapi.json').json()['paths'][
            '/api/v1/meetings/{meeting_id}/exports/{export_id}']['get']['responses']['200'][
                'content']['application/json']['schema']
        assert '$ref' not in schema
        assert {item['$ref'] for item in schema['anyOf']} == {
            '#/components/schemas/ExportDocument', '#/components/schemas/ReadableExportDocument'}
    replace_transcript(app, mid)
    assert client.get(result['download_url']).content == response.content


def test_readable_projection_groups_only_adjacent_known_speakers():
    from types import SimpleNamespace as NS
    from meettrace_backend.exports.render import readable_document, render_readable
    segments = [NS(speaker_id=speaker, text=text) for speaker, text in
                [('a', 'First'), ('a', 'second'), (None, 'Unknown one'), (None, 'Unknown two'),
                 ('a', 'Third'), ('b', 'Fourth'), ('a', 'Fifth')]]
    summary = NS(key_points=[NS(text='Point')], decisions=[NS(text='Decision')],
                 action_items=[NS(text='Act', owner='Speaker A', due_date='Friday'),
                               NS(text='Other', owner=None, due_date=None)])
    document = NS(is_demo=False, transcript=NS(speakers=[NS(speaker_id='a', label='Speaker A'),
                  NS(speaker_id='b', label='Speaker B')], segments=segments), summary=summary)
    content = readable_document(document)
    assert set(content) == {'transcript', 'summary'}
    assert [turn['text'] for turn in content['transcript']] == [
        'First second', 'Unknown one', 'Unknown two', 'Third', 'Fourth', 'Fifth']
    assert [turn['speaker'] for turn in content['transcript']][1:3] == ['Unknown speaker'] * 2
    assert content['summary']['action_items'] == [
        {'text': 'Act', 'owner': 'Speaker A', 'due_date': 'Friday'}, {'text': 'Other'}]
    assert 'Owner: Speaker A · Due: Friday' in render_readable(document, 'txt').decode()
    document.summary = None
    assert readable_document(document)['summary'] is None
