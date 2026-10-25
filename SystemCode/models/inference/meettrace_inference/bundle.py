"""Immutable self-contained model bundle. No experiment import or training access."""
import math
import importlib.metadata
import os
import re
from pathlib import Path, PurePosixPath
import numpy as np
from meettrace_asr.config import canonical_hash
from meettrace_data.io import DataError, digest, secure_path, write_json
from .policy import ROOT, POLICY, ASR_VERSION, ASR_PREFIX, VERSIONS, code_stamp, verify_stamp, source_identity, sources, alignment_version, load_json


def selection():return load_json(ROOT/'selection.lock.json')


def relative_name(name):
    if (not isinstance(name,str) or name in ('','.') or '\\' in name or ':' in name
            or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts
            or PurePosixPath(name).as_posix()!=name):
        raise DataError('unsafe bundle member name')
    return name


def file_inventory(root, expected):
    root=secure_path(root)
    if not root.is_dir():raise DataError('bundle directory absent')
    result=set();directories={str(PurePosixPath(name).parent) for name in expected}-{'.'}
    pending=[root];seen=0
    while pending:
        current=pending.pop()
        for path in current.iterdir():
            seen+=1
            if seen>len(expected)+len(directories):raise DataError('bundle member count exceeds exact inventory')
            secure_path(path);name=path.relative_to(root).as_posix()
            if path.is_file():
                if name not in expected:raise DataError('unknown bundle file')
                result.add(name)
            elif path.is_dir():
                if name not in directories or len(path.relative_to(root).parts)>1:
                    raise DataError('unknown or excessively nested bundle directory')
                pending.append(path)
            else:raise DataError('unsupported bundle member')
    return result


def validate(root, context):
    """Hash/schema/compatibility validation; independent of all old Dataset assets."""
    context.check();root=secure_path(root);manifest=load_json(root/'bundle.json')
    return validate_payload(root,manifest,context,published=True)


def metadata(root, context):
    """Cheap manifest/inventory compatibility only; not a weight-hash validation."""
    context.check();root=secure_path(root)
    return validate_payload(root,load_json(root/'bundle.json'),context,published=True,verify_contents=False)


def validate_payload(root, manifest, context, *, published,verify_contents=True):
    root=secure_path(root);lock=selection()
    keys={'schema','asr_version','alignment_version','bundle_identity_sha256','source_identity_sha256',
          'source_sha256','files','policy','weight_identity','export_provenance'}
    if set(manifest)!=keys or manifest['schema']!='meettrace-inference-bundle-v1':
        raise DataError('bundle manifest schema differs')
    if (canonical_hash(manifest['files'])!=canonical_hash(lock['files'])
            or canonical_hash(manifest['policy'])!=canonical_hash(POLICY)
            or manifest['weight_identity']!=lock['weight_identity']
            or canonical_hash(manifest['weight_identity'])!=lock['weight_identity_sha256']
            or manifest['asr_version']!=ASR_VERSION
            or ASR_PREFIX+canonical_hash(manifest['weight_identity'])[:32]!=ASR_VERSION):
        raise DataError('selected weights/processor/generation/policy identity differs')
    if manifest['source_identity_sha256']!=source_identity() or manifest['source_sha256']!=sources():
        raise DataError('bundle is incompatible with execution source')
    identity=canonical_hash({'files':manifest['files'],'policy':POLICY,
        'weight_identity_sha256':lock['weight_identity_sha256'],'source_identity_sha256':source_identity()})
    if manifest['bundle_identity_sha256']!=identity or manifest['alignment_version']!=alignment_version(identity):
        raise DataError('bundle/alignment identity differs')
    provenance=manifest['export_provenance']
    if (set(provenance)!={'code_stamp','selection_documents_sha256'}
            or provenance['selection_documents_sha256']!={k:v['sha256'] for k,v in lock['provenance_documents'].items()}):
        raise DataError('bundle selection provenance differs')
    stamp=provenance['code_stamp']
    if (not isinstance(stamp,dict) or set(stamp)!={'code_sha','working_tree_dirty','source_identity_sha256','source_sha256'}
            or not (stamp['code_sha'] is None or isinstance(stamp['code_sha'],str) and re.fullmatch('[0-9a-f]{40}',stamp['code_sha']))
            or not (stamp['working_tree_dirty'] is None or type(stamp['working_tree_dirty']) is bool)
            or (stamp['code_sha'] is None)!=(stamp['working_tree_dirty'] is None)
            or stamp['source_identity_sha256']!=manifest['source_identity_sha256']
            or stamp['source_sha256']!=manifest['source_sha256']):
        raise DataError('export code provenance schema/source binding differs')
    expected={relative_name(name) for name in lock['files']}|({'bundle.json'} if published else set())
    if file_inventory(root,expected)!=expected:raise DataError('bundle file set is incomplete or contains extras')
    if not verify_contents:return manifest
    for name,expected in lock['files'].items():
        context.check();path=secure_path(root/name)
        if not path.is_relative_to(root) or path.stat().st_size!=expected['bytes'] or digest(path)!=expected['sha256']:
            raise DataError('bundle file size/hash differs: '+name)
    context.check();return manifest


def inspect_tensors(path, expected, context):
    # NumPy framework only. Importing this module/preflight never imports torch.
    from safetensors import safe_open
    count=0
    with safe_open(str(secure_path(path)),framework='np',device='cpu') as handle:
        if set(handle.keys())!=set(expected):raise DataError('safetensors tensor name set differs')
        for name,record in expected.items():
            context.check();view=handle.get_slice(name)
            if view.get_shape()!=record['shape'] or view.get_dtype()!=record['dtype']:
                raise DataError('safetensors tensor shape/dtype differs')
            value=handle.get_tensor(name)
            if not np.isfinite(value).all():raise DataError('nonfinite model tensor')
            count+=math.prod(record['shape'])
            del value
    return {'tensors':len(expected),'elements':count,'all_finite':True}


def preflight(root, context):
    """CPU-only complete tensor scan and tokenizer metadata checks; no GPU load."""
    manifest=validate(root,context);lock=selection();result={}
    metadata_versions={name:importlib.metadata.version(name) for name in ('safetensors','numpy','tokenizers','huggingface-hub')}
    if any(version!=VERSIONS[name] for name,version in metadata_versions.items()):
        raise DataError('CPU metadata dependency version differs')
    for name,expected in lock['tensors'].items():
        result[name]=inspect_tensors(Path(root)/name,expected,context)
    from tokenizers import Tokenizer
    tokenizer=Tokenizer.from_file(str(Path(root)/'asr/tokenizer.json'))
    ids={token:tokenizer.token_to_id(token) for token in
         ('<|startoftranscript|>','<|en|>','<|transcribe|>','<|notimestamps|>','<|endoftext|>')}
    if list(ids.values())!=[50258,50259,50359,50363,50257]:
        raise DataError('Whisper tokenizer special-token mapping differs')
    # Actual HF set_prefix_tokens/encode is checked at strict runtime loading.
    context.check()
    return {'bundle_identity_sha256':manifest['bundle_identity_sha256'],'tensor_metadata':result,
            'tokenizer_ids':ids,'metadata_versions':metadata_versions,'cpu_metadata_only':True}


def export_bundle(output, context):
    """Export-only training dependencies are read here, never in load/preflight/infer."""
    from meettrace_data.manifest import REPOSITORY
    lock=selection();stamp=code_stamp();context.check()
    documents={}
    for name,spec in lock['provenance_documents'].items():
        path=secure_path(REPOSITORY/spec['path']);context.check()
        if digest(path)!=spec['sha256']:raise DataError('selection provenance document changed: '+name)
        documents[name]=load_json(path)
    weight=lock['weight_identity'];training=documents['training_identity'];binding=documents['training_binding']
    pointer=documents['selection_pointer']
    if (lock['provenance_documents']['training_plan']['sha256']!=weight['training_plan_sha256']
            or training['plan_sha256']!=weight['training_plan_sha256']
            or binding!=weight['training_binding'] or binding['plan_sha256']!=training['plan_sha256']
            or training['update']!=252 or training['maximum_updates']!=252
            or training['weights_sha256']!=weight['weights_sha256']
            or pointer['winner']!='medium_full' or pointer['training_update']!=252
            or pointer['weights_sha256']!=weight['weights_sha256']
            or pointer['training_plan_sha256']!=weight['training_plan_sha256']):
        raise DataError('selected medium training/selection binding differs')
    output=secure_path(output);output.mkdir(parents=True,exist_ok=False)
    try:
        for name,expected in lock['files'].items():
            context.check();relative_name(name)
            source=secure_path(REPOSITORY/lock['export_sources'][name]);destination=secure_path(output/name)
            if source.stat().st_size!=expected['bytes'] or digest(source)!=expected['sha256']:
                raise DataError('export source file changed: '+name)
            destination.parent.mkdir(parents=True,exist_ok=True)
            with source.open('rb') as src,destination.open('xb') as dst:
                for block in iter(lambda:src.read(1024*1024),b''):
                    context.check();dst.write(block)
                dst.flush();os.fsync(dst.fileno())
            if digest(destination)!=expected['sha256']:raise DataError('export copy differs')
        identity=canonical_hash({'files':lock['files'],'policy':POLICY,
            'weight_identity_sha256':lock['weight_identity_sha256'],'source_identity_sha256':source_identity()})
        manifest={'schema':'meettrace-inference-bundle-v1','asr_version':ASR_VERSION,
            'alignment_version':alignment_version(identity),'bundle_identity_sha256':identity,
            'source_identity_sha256':source_identity(),'source_sha256':sources(),'files':lock['files'],
            'policy':POLICY,'weight_identity':lock['weight_identity'],
            'export_provenance':{'code_stamp':stamp,'selection_documents_sha256':{k:v['sha256'] for k,v in lock['provenance_documents'].items()}}}
        validate_payload(output,manifest,context,published=False)
        context.check();verify_stamp(stamp)
    except BaseException as exc:
        # Incomplete export is never a valid bundle; keep evidence, do not reclaim others' files.
        write_json(output/'export-failure.json',{'success':False,'type':type(exc).__name__})
        raise
    # No cancellation check, scan, or cleanup that can fail follows final publication.
    write_json(output/'bundle.json',manifest)
    return manifest
