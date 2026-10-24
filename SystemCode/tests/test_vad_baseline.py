"""Original PCM fixtures; no downloads, training or paid API calls."""
import json
import subprocess
import sys
import wave
from pathlib import Path
import numpy as np
import pytest
from meettrace_vad.core import (energies, frame_labels, predict, intervals_from_frames,
                               score, aggregate)
from meettrace_vad import cli
from meettrace_data.index import SharedDataset
from meettrace_data.pipeline import prepare
from test_shared_ami_data import synthetic_dataset


def wav(path, samples, rate=16000):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(np.array(samples, dtype='<i2').tobytes())


def test_energy_silence_short_reply_and_real_tail(tmp_path):
    path = tmp_path / 'audio.wav'
    wav(path, [0] * 3200 + [16384] * 320 + [0] * 7)
    count, energy = energies(path)
    assert count == 3527
    assert energy[10] == pytest.approx(-6.020599913)
    prediction = predict(energy, -20)
    assert intervals_from_frames(prediction, count) == [{'start_sec': .2, 'end_sec': .22}]
    prediction[-1] = True
    assert intervals_from_frames(prediction, count)[0]['end_sec'] == count / 16000
    assert not predict(np.array([-np.inf]), -120).any()


def test_half_open_midpoints_and_partial_tail():
    labels = frame_labels(641, [{'start_sec': .01, 'end_sec': .03},
                               {'start_sec': .04, 'end_sec': 641 / 16000}])
    assert labels.tolist() == [True, False, True]
    with pytest.raises(ValueError):
        frame_labels(640, [{'start_sec': 0, 'end_sec': .05}])
    with pytest.raises(ValueError):
        frame_labels(640, [{'start_sec': .02, 'end_sec': .03}, {'start_sec': .01, 'end_sec': .02}])


def test_micro_counts_and_undefined_scores():
    a = score(np.array([True, True, False, False]), np.array([True, False, True, False]))
    assert a == dict(tp=1, fp=1, fn=1, tn=1, precision=.5, recall=.5, f1=.5)
    empty = score(np.zeros(10, dtype=bool), np.zeros(10, dtype=bool))
    assert empty['f1'] is None
    assert aggregate([a, empty])['f1'] == .5
    with pytest.raises(ValueError):
        score(np.array([True]), np.array([True, False]))


@pytest.mark.parametrize('threshold', [float('nan'), float('inf'), -121, 1])
def test_invalid_threshold(threshold):
    with pytest.raises(ValueError):
        predict(np.array([0.]), threshold)


def test_bad_audio(tmp_path):
    path = tmp_path / 'bad.wav'
    wav(path, [0] * 640, rate=8000)
    with pytest.raises(ValueError):
        energies(path)
    wav(path, [0] * 640)
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(ValueError, match='Truncated'):
        energies(path)


def test_shared_dataset_labels_tune_evaluate_and_guards(tmp_path, monkeypatch):
    root = tmp_path / 'Dataset'
    manifest = synthetic_dataset(root)
    # Test dataset integration in-process; worker OS limits are tested upstream.
    from meettrace_backend.audio.decoder import decode
    import meettrace_backend.audio.process as process
    monkeypatch.setattr(process, 'execute_decode', lambda source, output, stop: decode(source, output))
    prepare(manifest, root)
    monkeypatch.setattr(cli, 'REPOSITORY', tmp_path)
    monkeypatch.setattr(cli, 'SharedDataset', lambda path: SharedDataset(path, manifest))
    assert cli.main(['labels', '--output', 'Dataset/labels.json']) == 0
    labels = json.loads((root / 'labels.json').read_text())
    assert len(labels['meetings']) == 8
    assert all(m['split'] == 'train' for m in labels['meetings'])
    assert all(m['speech_frames'] + m['silence_frames'] == 25 for m in labels['meetings'])
    assert cli.main(['tune', '--split', 'dev', '--output', 'Dataset/selection.json']) == 0
    selection = json.loads((root / 'selection.json').read_text())
    assert len(selection['trials']) == 46
    args = ['evaluate', '--split', 'dev', '--selection', 'Dataset/selection.json', '--output', 'Dataset/eval.json']
    assert cli.main(args) == 0
    result = json.loads((root / 'eval.json').read_text())
    assert len(result['meetings']) == 4
    assert sum(result['micro'][k] for k in ['tp', 'tn', 'fp', 'fn']) == 100
    assert cli.main(args) == 0  # immutable identical replay
    for arguments in [
        ['tune', '--split', 'test', '--allow-test', '--output', 'Dataset/bad.json'],
        ['evaluate', '--split', 'test', '--output', 'Dataset/bad.json'],
        ['labels', '--output', '../outside.json'],
        ['evaluate', '--split', 'dev', '--output', 'Dataset/bad.json'],
    ]:
        with pytest.raises(SystemExit) as error:
            cli.main(arguments)
        assert error.value.code == 2
    selection['manifest_sha256'] = 'wrong'
    (root / 'selection.json').write_text(json.dumps(selection))
    with pytest.raises(SystemExit):
        cli.main(args)


def test_cli_help_from_other_directory(tmp_path):
    script = Path(__file__).resolve().parents[1] / 'models/vad/run.py'
    result = subprocess.run([sys.executable, str(script), '--help'], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0
    assert 'tune' in result.stdout


def test_energy_streaming_blocks_keep_frame_alignment(tmp_path):
    path = tmp_path / 'long.wav'
    # Cross the 4096-frame IO boundary with one full frame and a partial tail.
    samples = np.concatenate([np.zeros(4096 * 320, dtype=np.int16),
                              np.full(320, -32768, dtype=np.int16),
                              np.full(3, 8192, dtype=np.int16)])
    wav(path, samples)
    count, values = energies(path)
    assert len(values) == 4098
    assert np.isneginf(values[:4096]).all()
    assert values[-2] == 0.0
    assert values[-1] == pytest.approx(-12.0411998266)
    assert intervals_from_frames(predict(values, -20), count) == [
        {'start_sec': 4096 * .02, 'end_sec': len(samples) / 16000}]
