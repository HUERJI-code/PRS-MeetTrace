"""Predeclared arms, source freeze and hash-only input provenance."""
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from meettrace_asr.config import canonical_hash
from meettrace_data.io import DataError, secure_path, write_json
from meettrace_data.manifest import REPOSITORY

ROOT=Path(__file__).parent
MEETINGS=tuple('ES2011'+c for c in 'abcd')
ARMS=tuple({'id':f'g{int(g*100):02d}-p{int(p*100):02d}','geo':g,'peak':p}
           for g in (.5,.35,.2,.1) for p in (.2,.1))+({'id':'g50-p00','geo':.5,'peak':0.},)
SEED='meettrace-threshold-cases-v1'
PROTOCOL={'name':'frozen-ft-global-threshold-v1','arms':ARMS,'case_seed':SEED,'cases_per_stratum':3,
 'case_strata':['equal-midpoint-le0.2-score-reject','non-equal-word','repeated-reference-token',
                'raw-midpoint-gt1','baseline-passed'],
 'mandatory':[('ES2011b','asr-001225'),('ES2011a','asr-000665'),('ES2011a','asr-001746')],
 'intervention':'only geometric and peak posterior masks; all raw paths and other gates frozen',
 'redundancy':'geo>=.2 makes peak .1/.2 identical; geo .5/peak0 equals baseline; nine registered arms are not nine independent effective choices',
 'internal_blank':'frozen original flag only; no first/last frame fields available to rederive it',
 'reference_barrier':'all blind arms published and strict reload before reference JSON parsing',
 'limits':{'json_bytes':64*1024**2,'files':2048,'clip_seconds':35,'output_bytes':512*1024**2},
 'warning':'automatic reference/lexical pairing are risk proxies, never manual accuracy or false-acceptance gold'}


def read(path):
    path=secure_path(path)
    if not path.is_file() or path.stat().st_size>PROTOCOL['limits']['json_bytes']:raise DataError('missing/oversized JSON')
    return json.loads(path.read_text(encoding='utf8'))


def digest(path,context):
    h=hashlib.sha256()
    with secure_path(path).open('rb') as stream:
        while block:=stream.read(1024*1024):context.check();h.update(block)
    context.check();return h.hexdigest()


def sources():
    paths=[*ROOT.glob('*.py'),*ROOT.glob('*.json'),ROOT.parent/'run_threshold_ablation.py']
    return {p.relative_to(REPOSITORY).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def freeze():
    if subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip():raise DataError('clean committed experiment required')
    return {'head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            'source_sha256':sources(),'protocol_sha256':canonical_hash(PROTOCOL)}


def check_freeze(stamp):
    if freeze()!=stamp:raise DataError('experiment source/head drift')


def validate(context):
    lock=read(ROOT/'binding.json')
    if set(lock)!={'schema','historical_freeze','files'} or lock['schema']!='meettrace-threshold-binding-v1':raise DataError('binding schema differs')
    for name,sha in lock['files'].items():
        path=Path(name)
        if path.is_absolute() or '..' in path.parts or not path.parts:raise DataError('unsafe binding path')
        if digest(REPOSITORY/path,context)!=sha:raise DataError('bound input changed: '+name)
    return lock


def publish(out,name,value,context,stamp):
    # The success manifest is not visible until cancellation/source checks have
    # completed after serialization, writing and fsync. No fallible work follows
    # the atomic commit except best-effort removal of our own temporary file.
    encoded=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    if len(encoded)>PROTOCOL['limits']['json_bytes']:raise DataError('success JSON budget exceeded')
    output_budget(out,extra_bytes=len(encoded),extra_files=1)
    context.check();fd,temp=tempfile.mkstemp(prefix='.threshold-success-',dir=out)
    raw_owned=True
    try:
        stream=os.fdopen(fd,'wb');raw_owned=False
        with stream:
            stream.write(encoded);stream.flush();os.fsync(stream.fileno())
        check_freeze(stamp);context.check()
        os.link(temp,secure_path(out/name))
    finally:
        if raw_owned:
            try:os.close(fd)
            except OSError:pass
        try:Path(temp).unlink()
        except OSError:pass


def output_budget(out,extra_bytes=0,extra_files=0):
    paths=list(out.iterdir())
    if len(paths)+extra_files>PROTOCOL['limits']['files'] or any(not path.is_file() or path.is_symlink() for path in paths):raise DataError('output file set/budget exceeded')
    if sum(path.stat().st_size for path in paths)+extra_bytes>PROTOCOL['limits']['output_bytes']:raise DataError('output byte budget exceeded')


def run_path(value):
    path=Path(value)
    if not path.is_absolute():path=REPOSITORY/path
    path=secure_path(path)
    if not path.is_relative_to(REPOSITORY/'Dataset') or '..' in Path(value).parts:raise DataError('output must stay inside Dataset')
    return path
