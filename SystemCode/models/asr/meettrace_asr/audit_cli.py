"""Separate diagnostic entry point. No changes to baseline configuration/scoring."""
import argparse
import importlib.metadata
import hashlib
import html
import json
import os
import signal
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
import xml.etree.ElementTree as ET
from .audit import audit, select_cases, pcm_statistics
from .scoring import normalize, score
from rapidfuzz.distance import Levenshtein
from .config import Config, dataset_path, canonical_hash, LOCK
from meettrace_data.io import digest, write_json
from meettrace_data.manifest import REPOSITORY
from meettrace_data.index import SharedDataset


MEETINGS = {'ES2011a': 38, 'ES2011b': 53, 'ES2011c': 54, 'ES2011d': 67}


def bind_summary(frozen, observed):
    published = {k: v for k, v in frozen.items() if k not in ('publication_notes', 'source_sha256', 'hardware')}
    if canonical_hash(published) != canonical_hash(observed):
        raise ValueError('baseline summary differs from committed experiment')


def bind_prediction(mid, prediction, reference, frozen):
    pinned = next(m for m in frozen['meetings'] if m['meeting_id'] == mid)
    if (canonical_hash(prediction) != pinned['prediction_sha256'] or canonical_hash(reference) != pinned['reference_sha256']
            or prediction['config_sha256'] != frozen['config_sha256'] or prediction['model_revision'] != frozen['config']['revision']
            or prediction['duration_sec'] != pinned['duration_sec'] or prediction['samples'] != round(pinned['duration_sec'] * 16000)
            or len(prediction['chunks']) != MEETINGS[mid]):
        raise ValueError('prediction/reference differs from pinned baseline identity')


def span_diagnostics(result, chunk, start, end, text):
    """Reference-start subset; matched edit paths are descriptive, not word truth."""
    span_ref = [(i, t) for i, t in enumerate(result['reference_tokens']) if start / 16000 <= t['start_sec'] < end / 16000]
    deleted = {e['reference_index'] for e in result['edit_operations'] if e['operation'] == 'delete'}
    matched = {span_ref[i][0] for op in Levenshtein.opcodes([t['token'] for _, t in span_ref], normalize(text)) if op.tag == 'equal' for i in range(op.src_start, op.src_end)}
    eligible = {i for i, t in span_ref if i in deleted and chunk['start_sample'] / 16000 <= t['start_sec'] < chunk['end_sample'] / 16000}
    return {'reference_token_indices': [i for i, _ in span_ref],
            'reference_text': ' '.join(t['token'] for _, t in span_ref),
            'span_reference_score_diagnostic_only': score(' '.join(t['token'] for _, t in span_ref), text),
            'path_dependent_baseline_deleted_tokens_in_common_span': len(eligible),
            'path_dependent_matches_of_those_tokens': len(matched & eligible)}


def excerpt(source, target, start, end):
    with wave.open(str(source), 'rb') as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (1, 16000, 2):
            raise ValueError('unexpected PCM format')
        if not 0 <= start < end <= audio.getnframes() or end - start > 480000:
            raise ValueError('diagnostic excerpt must be within source and <=30 seconds')
        audio.setpos(start)
        pcm = audio.readframes(end - start)
    if len(pcm) != (end - start) * 2:
        raise ValueError('incomplete source PCM')
    with wave.open(str(target), 'wb') as out:
        out.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        out.writeframes(pcm)
    return pcm, {'start_sample': start, 'end_sample': end, 'start_sec': start / 16000,
                 'end_sec': end / 16000, 'wav_sha256': digest(target),
                 'pcm_sha256': hashlib.sha256(pcm).hexdigest(), **pcm_statistics(pcm)}


def _run(argv, state):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', default='Dataset/runs/asr/dev-baseline-v2')
    parser.add_argument('--output', required=True)
    parser.add_argument('--decode', action='store_true', help='bounded original/shifted/short-span audio-only diagnostic decodes')
    parser.add_argument('--native-timestamps', action='store_true', help='also decode each selected original window with native timestamp tokens; not forced word alignment')
    args = parser.parse_args(argv)
    if args.native_timestamps and not args.decode:
        parser.error('--native-timestamps requires --decode')
    source, out = dataset_path(args.baseline), dataset_path(args.output)
    if out.exists():
        raise ValueError('output exists; evidence is immutable, choose a new directory')
    out.mkdir(parents=True)
    state['out'] = out
    from meettrace_backend.pipeline.contracts import Context
    context = Context(state['stop'], time.monotonic() + 3600)
    context.check()
    data = SharedDataset(REPOSITORY / 'Dataset')
    frozen = json.loads((REPOSITORY / 'SystemCode/experiments/whisper-small-dev-baseline.summary.json').read_text(encoding='utf8'))
    observed = json.loads((source / 'summary.json').read_text(encoding='utf8'))
    bind_summary(frozen, observed)
    prepared = {}
    for mid in MEETINGS:
        context.check()
        reference = data.reference(mid)
        prediction = json.loads((source / (mid + '.prediction.json')).read_text(encoding='utf8'))
        bind_prediction(mid, prediction, reference, frozen)
        audio = REPOSITORY / 'Dataset/prepared/ami-selected-v1' / (mid + '.wav')
        original = REPOSITORY / 'Dataset/raw/audio' / (mid + '.Array1-01.wav')
        if digest(audio) != prediction['audio_sha256'] or digest(original) != digest(audio):
            raise ValueError('source/normalized/prediction audio identity differs')
        prepared[mid] = (reference, prediction, audio)
    runtime = None
    if args.decode:
        from .runtime import Runtime
        os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                          HF_HOME=str(dataset_path('Dataset/cache/huggingface')),
                          CUBLAS_WORKSPACE_CONFIG=':4096:8')
        runtime = Runtime(Config(), context)
    summary = {'selection': 'reference-assisted: per meeting max-D window, longest D-run window, lowest-D/ref >=30-word control; ties earliest; deduplicated',
               'limitations': 'No subjective listening performed. RMS is not intelligibility. Global edit-path attribution may slide repeated/overlapped words. Word times are upstream forced alignment. Overlap means positive intersection with a different agent lexical word, not segment/pause overlap. Diagnostic shifted/short-span decodes are not a corpus benchmark.',
               'git_sha': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip(),
               'working_tree_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=REPOSITORY, text=True).strip()),
               'model_revision': LOCK['revision'], 'config_sha256': Config().identity(),
               'command': sys.argv, 'dependencies': {name: importlib.metadata.version(name) for name in ('rapidfuzz', 'numpy', 'torch', 'transformers', 'safetensors')} if args.decode else {},
               'source_hashes': {p.name: digest(p) for p in Path(__file__).parent.glob('*.py')},
               'meetings': [], 'cases': []}
    pages = ['<!doctype html><meta charset="utf-8"><title>ASR omission audit</title><h1>Reference-assisted omission audit</h1><p>' + html.escape(summary['limitations']) + '</p>']
    for mid, (reference, prediction, audio) in prepared.items():
        context.check()
        result = audit(reference, prediction)
        # Independently compare each prepared lexical event to its source XML ID/text/times.
        checked = 0
        for speaker in reference['speakers']:
            context.check()
            xml = REPOSITORY / 'Dataset/raw/annotations' / speaker['words'][0]['provenance']['file']
            events = {e.attrib.get('{http://nite.sourceforge.net/}id'): e for e in ET.parse(xml).getroot()}
            for word in speaker['words']:
                if not word['lexical']:
                    continue
                event = events[word['id']]
                if (''.join(event.itertext()).strip() != word['text']
                        or float(event.attrib['starttime']) != word['time']['start_sec']
                        or float(event.attrib['endtime']) != word['time']['end_sec']):
                    raise ValueError('prepared lexical event differs from source XML')
                checked += 1
        write_json(out / (mid + '.audit.json'), result)
        summary['meetings'].append({'meeting_id': mid, 'score': result['score'], 'strata': result['strata'],
                                    'source_xml_lexical_events_checked': checked,
                                    'prediction_file_sha256': digest(source / (mid + '.prediction.json')),
                                    'reference_sha256': canonical_hash(reference), 'audio_sha256': digest(audio),
                                    'windows': result['windows']})
        for selected in select_cases(result):
            context.check()
            c = selected['chunk']
            chunk = prediction['chunks'][c]
            case_id = f'{mid}-c{c:03d}'
            ref = [t for t in result['reference_tokens'] if chunk['start_sample'] / 16000 <= t['start_sec'] < chunk['end_sample'] / 16000]
            case = {'case_id': case_id, **selected, 'window': result['windows'][c], 'variants': []}
            runs = [r for r in result['deletion_runs'] if chunk['start_sample'] / 16000 <= r['start_sec'] < chunk['end_sample'] / 16000]
            variants = [('original', chunk['start_sample'], chunk['end_sample'])]
            for shift in (-80000, 80000):
                start = max(0, min(prediction['samples'] - 480000, chunk['start_sample'] + shift))
                variants.append((f'shift_{shift // 16000:+d}s', start, min(start + 480000, prediction['samples'])))
            if runs:
                run = runs[0]
                center = round((run['start_sec'] + run['end_sec']) * 8000)
                start = max(0, center - 120000)
                variants.append(('run_context_15s', start, min(start + 240000, prediction['samples'])))
            pages.append('<h2>' + case_id + '</h2><pre>' + html.escape(json.dumps(case, indent=2)) + '</pre><p>Reference (start-time selection): ' + html.escape(' '.join(t['token'] for t in ref)) + '</p><p>Baseline: ' + html.escape(chunk['text']) + '</p>')
            for name, start, end in variants:
                context.check()
                filename = case_id + '-' + name + '.wav'
                pcm, identity = excerpt(audio, out / filename, start, end)
                variant = {'name': name, 'clip': filename, **identity}
                variant['per_second_pcm'] = [pcm_statistics(pcm[i:i + 32000]) for i in range(0, len(pcm), 32000)]
                span_ref = [(i, t) for i, t in enumerate(result['reference_tokens']) if start / 16000 <= t['start_sec'] < end / 16000]
                variant['reference_token_indices'] = [i for i, _ in span_ref]
                variant['reference_text'] = ' '.join(t['token'] for _, t in span_ref)
                if runtime:
                    import numpy as np
                    started = time.perf_counter()
                    text = runtime.decode(np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768, context)
                    variant.update(text=text, generation=runtime.last_decode.copy(), decode_seconds=time.perf_counter() - started)
                    variant.update(span_diagnostics(result, chunk, start, end, text))
                    if name == 'original':
                        variant['matches_baseline_text'] = text == chunk['text']
                        if args.native_timestamps:
                            features = runtime.processor(np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768, sampling_rate=16000, return_tensors='pt', return_attention_mask=True)
                            context.check()
                            started = time.perf_counter()
                            class Check(runtime.StoppingCriteria):
                                def __call__(self, input_ids, scores, **kwargs):
                                    context.check()
                                    return False
                            with runtime.torch.inference_mode():
                                native = runtime.model.generate(features.input_features.to(runtime.config.device, dtype=runtime.dtype), attention_mask=features.attention_mask.to(runtime.config.device), language='english', task='transcribe', do_sample=False, num_beams=1, max_new_tokens=440, return_timestamps=True, return_segments=True, condition_on_prev_tokens=False, temperature=0.0, return_dict_in_generate=True, stopping_criteria=runtime.StoppingCriteriaList([Check()]))
                            runtime.synchronize()
                            context.check()
                            ids = native['sequences']
                            variant['native_timestamp_diagnostic'] = {'text': runtime.processor.batch_decode(ids, skip_special_tokens=True)[0].strip(), 'tokens': runtime.processor.tokenizer.convert_ids_to_tokens(ids[0].tolist()), 'decode_seconds': time.perf_counter() - started, 'segments': [{'start_sec_relative_to_clip': float(s['start']), 'end_sec_relative_to_clip': float(s['end']), 'text': runtime.processor.tokenizer.decode(s['tokens'], skip_special_tokens=True)} for s in native['segments'][0]], 'changed_parameter': 'return_timestamps=True; native model segment tokens/within-window seeking, not word alignment; aggregate output is not raw EOS evidence'}
                            native_result = variant['native_timestamp_diagnostic']
                            native_result.update(span_diagnostics(result, chunk, start, end, native_result['text']))
                            native_result['predicted_segment_outside_input'] = any(s['start_sec_relative_to_clip'] < 0 or s['end_sec_relative_to_clip'] > (end-start)/16000 for s in native_result['segments'])
                case['variants'].append(variant)
                pages.append('<h3>' + html.escape(name) + '</h3><audio controls src="' + html.escape(filename, quote=True) + '"></audio><pre>' + html.escape(json.dumps(variant, indent=2)) + '</pre>')
            summary['cases'].append(case)
        print(json.dumps({'meeting_id': mid, 'windows': len(result['windows']), 'source_events_checked': checked}), flush=True)
    context.check()
    if summary['source_hashes'] != {p.name: digest(p) for p in Path(__file__).parent.glob('*.py')}:
        raise ValueError('audit source changed during run')
    (out / 'index.html').write_text('\n'.join(pages), encoding='utf8')
    context.check()
    write_json(out / 'summary.json', summary)
    return 0


def main(argv=None):
    """Cancellation and failures retain partial evidence without publishing success."""
    state = {'stop': threading.Event()}
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in handlers:
        signal.signal(sig, lambda *_: state['stop'].set())
    try:
        return _run(argv, state)
    except (Exception, KeyboardInterrupt) as exc:
        from meettrace_backend.pipeline.contracts import Cancelled
        cancelled = isinstance(exc, (Cancelled, KeyboardInterrupt)) or state['stop'].is_set()
        failure = {'state': 'cancelled' if cancelled else 'failed', 'error_type': type(exc).__name__, 'success_summary_published': False}
        if 'out' in state:
            try:
                write_json(state['out'] / 'failure.json', failure)
            except Exception:
                pass
        print(json.dumps(failure), file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
