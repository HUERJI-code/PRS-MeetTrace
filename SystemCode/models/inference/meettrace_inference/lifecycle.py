"""Cooperative bounded contexts and a shared deployment GPU lease."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import time
import traceback
import uuid
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_data.io import DataError, secure_path
from meettrace_data.manifest import REPOSITORY
from .policy import POLICY


class Busy(RuntimeError):
    """A cooperating invocation already owns this deployment's CUDA:0 lease."""


class InferenceFailure(RuntimeError):
    """Sanitized stage failure; deliberately carries no original model traceback."""


def scrub_failure(exc, stage):
    failure=Cancelled('Inference cancelled or deadline exceeded.') if isinstance(exc,Cancelled) else InferenceFailure(stage+' failed; no success result was published.')
    stages={'Whisper loading','Robust loading','asr','alignment','asr release','alignment release'}
    inherited_stage=getattr(exc,'stage',None)
    failure.stage=inherited_stage if type(inherited_stage) is str and inherited_stage in stages else stage if stage in stages else 'inference'
    allowed={'DataError','RuntimeError','ValueError','TypeError','OSError','MemoryError','Cancelled','InferenceFailure'}
    inherited_cause=getattr(exc,'cause_type',None)
    failure.cause_type=inherited_cause if type(inherited_cause) is str and inherited_cause in allowed else type(exc).__name__ if type(exc).__name__ in allowed else 'Exception'
    resources=getattr(exc,'resource_after_close',None)
    if type(resources) is dict:
        keys={'cuda_allocated_bytes_after_close','cuda_reserved_bytes_after_close'}
        failure.resource_after_close={key:resources[key] for key in keys if key in resources and type(resources[key]) is int and resources[key]>=0}
    if exc.__traceback__ is not None:traceback.clear_frames(exc.__traceback__)
    exc.__traceback__=None;exc.__cause__=None;exc.__context__=None
    return failure


def bounded_context(context):
    if not isinstance(context,Context) or not math.isfinite(context.deadline):
        raise DataError('finite caller Context required')
    context.check()
    return Context(context.stop,min(context.deadline,time.monotonic()+POLICY['maximum_deadline_seconds']))


def deadline_context(stop, timeout=1800):
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<timeout<=POLICY['maximum_deadline_seconds']:
        raise DataError('deadline must be finite and within 1..21600 seconds')
    return Context(stop,time.monotonic()+timeout)


def lease_directory(value=None):
    value=value if value is not None else os.environ.get('MEETTRACE_GPU_LEASE_DIRECTORY')
    if value is not None and not Path(value).is_absolute():raise DataError('custom shared lease directory must be absolute')
    return secure_path(value if value is not None else REPOSITORY/'Dataset/runtime/inference-gpu-leases')


@contextmanager
def gpu_lease(context, directory=None):
    """All bundles use cuda0.lock in one explicit deployment directory.

    This is not a driver lock. Other checkouts/deployments must select this same
    directory, and arbitrary external CUDA applications remain uncoordinated.
    """
    context.check();directory=lease_directory(directory);directory.mkdir(parents=True,exist_ok=True)
    directory=secure_path(directory);path=secure_path(directory/'cuda0.lock');token=uuid.uuid4().hex
    value={'schema':'meettrace-gpu-lease-v1','pid':os.getpid(),'token':token,'created_unix':time.time()}
    try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:raise Busy('CUDA:0 deployment lease is busy; stale owners are never reclaimed automatically') from None
    created=os.fstat(fd);owned_identity=(created.st_dev,created.st_ino)
    descriptor_owned=True
    try:
        stream=os.fdopen(fd,'w',encoding='utf8',newline='\n')
        descriptor_owned=False  # ownership transferred exactly once to stream
        with stream:
            json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
        context.check();yield value
    finally:
        if descriptor_owned:os.close(fd)
        # Do not unlink a replaced lease or another invocation's lock.
        secure_path(path)
        if path.is_file():
            try:owner=json.loads(path.read_text(encoding='utf8'))
            except (OSError,ValueError):owner={}
            status=path.stat()
            same_file=(status.st_dev,status.st_ino)==owned_identity
            same_token=owner.get('token')==token and owner.get('pid')==os.getpid()
            incomplete_own_file=same_file and not owner
            if same_file and (same_token or incomplete_own_file):path.unlink()
