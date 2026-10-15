"""Original synthetic fixtures: no AMI/model/GPU access in CI."""
import struct
import wave
import threading
import pytest
from meettrace_asr.audit import audit, reference_tokens, select_cases, pcm_statistics
from meettrace_asr.audit_cli import excerpt, bind_summary, bind_prediction, span_diagnostics
from meettrace_asr.config import canonical_hash
from meettrace_asr.scoring import score, reference_text


def word(identifier, text, start, end):
    return {'id': identifier, 'text': text, 'lexical': True,
            'time': {'start_sec': start, 'end_sec': end},
            'provenance': {'nxt_id': identifier, 'timing': 'upstream_forced_alignment'}}


def reference():
    return {'speakers': [
        {'agent': 'B', 'words': [word('b', 'yes', 29.8, 30.2)]},
        {'agent': 'A', 'words': [word('a0', "Café can't", 1, 2), word('a1', 're-do', 29.5, 30),
                                 word('a2', 'done', 31, 32)]}]}


def prediction():
    return {'samples': 960000, 'text': 'cafe cant yes done', 'chunks': [
        {'start_sample': 0, 'end_sample': 480000, 'text': 'cafe cant yes'},
        {'start_sample': 480000, 'end_sample': 960000, 'text': 'done'}]}


def test_mapping_normalization_and_overlap_boundaries():
    tokens = reference_tokens(reference())
    assert [t['token'] for t in tokens] == ['cafe', 'cant', 're', 'do', 'yes', 'done']
    assert [t['word_id'] for t in tokens[:2]] == ['a0', 'a0']
    assert tokens[2]['part'] == 0 and tokens[3]['part'] == 1
    result = audit(reference(), prediction())
    assert result['score'] == score(reference_text(reference()), prediction()['text'])
    assert result['windows'][0]['attributed_deletions'] == 2
    assert result['windows'][1]['attributed_deletions'] == 0
    assert result['deletion_runs'][0]['words'] == 2
    assert [t['overlap'] for t in result['reference_tokens']] == [False, False, True, True, True, False]
    assert result['hypothesis_tokens'][-1]['chunk'] == 1
    assert not result['reference_tokens'][0]['boundary_2sec']


@pytest.mark.parametrize('change', ['gap', 'overlap', 'length', 'text', 'partition'])
def test_reject_inconsistent_prediction(change):
    value = prediction()
    if change == 'gap': value['chunks'][1]['start_sample'] += 1
    if change == 'overlap': value['chunks'][1]['start_sample'] -= 1
    if change == 'length': value['samples'] += 1
    if change == 'text': value['text'] += ' extra'
    if change == 'partition':
        value['chunks'][0]['end_sample'] = 400000
        value['chunks'][1]['start_sample'] = 400000
    with pytest.raises(ValueError):
        audit(reference(), value)


def test_selection_predeclared_ties_controls_deduplication():
    rows = [{'chunk': i, 'start_sec': i * 30, 'end_sec': (i+1)*30,
             'reference_words': 40, 'attributed_deletions': d, 'deletion_rate': d/40}
            for i, d in enumerate([20, 20, 1, 1])]
    result = {'windows': rows, 'deletion_runs': [{'start_sec': 2}]}
    assert select_cases(result) == [{'chunk': 0, 'reasons': ['max_deletions', 'longest_run']},
                                    {'chunk': 2, 'reasons': ['low_deletion_control']}]


def test_pcm_offsets_bytes_hash_and_signal(tmp_path):
    source = tmp_path / 'source.wav'
    pcm = struct.pack('<hhhhhh', 0, 1, -32768, 32767, 5, 0)
    with wave.open(str(source), 'wb') as out:
        out.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        out.writeframes(pcm)
    target = tmp_path / 'clip.wav'
    clip, identity = excerpt(source, target, 2, 4)
    assert clip == pcm[4:8]
    assert identity['frames'] == 2 and identity['pcm_bytes'] == 4
    assert identity['clipped_fraction'] == 1
    assert identity['start_sec'] == 2/16000
    assert pcm_statistics(bytes(8))['rms_dbfs'] is None
    for start, end in [(-1, 2), (2, 2), (0, 7), (0, 480001)]:
        with pytest.raises(ValueError): excerpt(source, target, start, end)


def test_scoring_repetitions_insertions_empty_reference_and_ties():
    ref = {'speakers': [{'agent': 'A', 'words': [word('a', 'go go go', 0, 1)]}]}
    pred = {'samples': 480000, 'text': 'go now', 'chunks': [
        {'start_sample': 0, 'end_sample': 480000, 'text': 'go now'}]}
    result = audit(ref, pred)
    assert result['score'] == score('go go go', 'go now')
    ref['speakers'][0]['words'] = []
    result = audit(ref, pred)
    assert result['score']['insertions'] == 2 and result['score']['wer'] is None


def test_publication_metadata_allowlist_and_tamper_binding():
    observed = {'config_sha256': 'cfg', 'config': {'revision': 'rev'}, 'meetings': []}
    frozen = {**observed, 'hardware': {}, 'source_sha256': {}, 'publication_notes': 'publication'}
    bind_summary(frozen, observed)
    with pytest.raises(ValueError): bind_summary(frozen, {**observed, 'unknown': 1})
    with pytest.raises(ValueError): bind_summary(frozen, {**observed, 'config_sha256': 'changed'})
    ref, pred = reference(), prediction()
    pred.update(config_sha256='cfg', model_revision='rev', duration_sec=60)
    pred['chunks'] = [pred['chunks'][0]] * 38
    frozen['meetings'] = [{'meeting_id': 'ES2011a', 'prediction_sha256': canonical_hash(pred),
                            'reference_sha256': canonical_hash(ref), 'duration_sec': 60}]
    bind_prediction('ES2011a', pred, ref, frozen)
    for field, value in [('model_revision', 'other'), ('config_sha256', 'other'), ('samples', 1), ('text', 'tampered')]:
        with pytest.raises(ValueError): bind_prediction('ES2011a', {**pred, field: value}, ref, frozen)


def test_safe_failure_and_cancellation_do_not_publish_summary(tmp_path, monkeypatch, capsys):
    from meettrace_asr import audit_cli
    from meettrace_backend.pipeline.contracts import Cancelled
    failure = []
    def run(argv, state):
        state['out'] = tmp_path
        raise Cancelled('sensitive internal detail')
    monkeypatch.setattr(audit_cli, '_run', run)
    monkeypatch.setattr(audit_cli, 'write_json', lambda path, value: failure.append((path, value)))
    assert audit_cli.main([]) == 130
    assert failure[0][0].name == 'failure.json'
    assert 'sensitive' not in capsys.readouterr().err
    assert not (tmp_path / 'summary.json').exists()


def test_no_decode_cancellation_before_read_or_publish(tmp_path, monkeypatch):
    from meettrace_asr import audit_cli
    from meettrace_backend.pipeline.contracts import Cancelled
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(audit_cli, 'dataset_path', lambda value: tmp_path / value)
    # Cancelled Context must be checked before dataset/metadata access.
    monkeypatch.setattr(audit_cli, 'SharedDataset', lambda _: pytest.fail('read after cancellation'))
    with pytest.raises(Cancelled):
        audit_cli._run(['--output', 'out'], {'stop': stop})


def test_span_diagnostics_use_own_reference_and_path_dependent_matches():
    result = audit(reference(), prediction())
    own = span_diagnostics(result, prediction()['chunks'][0], 29*16000, 31*16000, 're do yes')
    assert own['reference_text'] == 're do yes'
    assert own['span_reference_score_diagnostic_only']['errors'] == 0
    assert own['path_dependent_baseline_deleted_tokens_in_common_span'] == 2
    assert own['path_dependent_matches_of_those_tokens'] == 2
    # Recording start is not an internal 30-second cut, actual cut at30 is.
    assert not result['reference_tokens'][0]['boundary_2sec']
    assert result['reference_tokens'][-1]['boundary_2sec']
