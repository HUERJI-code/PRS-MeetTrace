"""Repository-relative explicit medium adoption. Missing bundles fail closed."""
from pathlib import Path
from meettrace_data.manifest import REPOSITORY
from meettrace_data.io import DataError, secure_path
from .policy import ROOT, load_json


def default_bundle():
    profile=load_json(ROOT/'default.profile.json')
    if set(profile)!={'schema','bundle'} or profile['schema']!='meettrace-inference-default-v1':
        raise DataError('default inference profile schema differs')
    raw=Path(profile['bundle'])
    if raw.is_absolute() or '..' in raw.parts or raw.as_posix()!='Dataset/bundles/medium-default-v2':
        raise DataError('default bundle must be the selected repository-relative medium bundle')
    return secure_path(REPOSITORY/raw)
