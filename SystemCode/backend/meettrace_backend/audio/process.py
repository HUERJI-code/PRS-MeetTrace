"""Bounded subprocesses: no global tools, output logs or network decoder IO."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from .decoder import AudioFailure
from .types import PreparedAudio

class WindowsJob:
    def __init__(self,process,memory_bytes,*,active_process_limit=2):
        self.handle=None
        if os.name!='nt':return
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_=[('PerProcessUserTimeLimit',ctypes.c_int64),('PerJobUserTimeLimit',ctypes.c_int64),('LimitFlags',wintypes.DWORD),('MinimumWorkingSetSize',ctypes.c_size_t),('MaximumWorkingSetSize',ctypes.c_size_t),('ActiveProcessLimit',wintypes.DWORD),('Affinity',ctypes.c_size_t),('PriorityClass',wintypes.DWORD),('SchedulingClass',wintypes.DWORD)]
        class Counters(ctypes.Structure):
            _fields_=[(name,ctypes.c_uint64) for name in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
        class Extended(ctypes.Structure):
            _fields_=[('BasicLimitInformation',Basic),('IoInfo',Counters),('ProcessMemoryLimit',ctypes.c_size_t),('JobMemoryLimit',ctypes.c_size_t),('PeakProcessMemoryUsed',ctypes.c_size_t),('PeakJobMemoryUsed',ctypes.c_size_t)]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateJobObjectW.restype=wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.CreateJobObjectW(None,None)
        if not handle:raise AudioFailure('audio_decode_failed')
        limits=Extended();limits.BasicLimitInformation.LimitFlags=0x2000|0x8;# Windows venv redirector + real interpreter both belong to the job.
        limits.BasicLimitInformation.ActiveProcessLimit=active_process_limit
        if memory_bytes is not None:
            limits.BasicLimitInformation.LimitFlags|=0x100
            limits.ProcessMemoryLimit=memory_bytes
        if not kernel.SetInformationJobObject(handle,9,ctypes.byref(limits),ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(handle,wintypes.HANDLE(int(process._handle))):
            kernel.CloseHandle(handle);raise AudioFailure('audio_decode_failed')
        self.handle=handle;self.kernel=kernel

    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None


def execute_decode(source,output,stop,*,timeout=120.0,max_duration=3600.0,max_output_bytes=115200044):
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    env['PYTHONPATH']=str(Path(__file__).resolve().parents[2])
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    process=None;job=None
    try:
        process=subprocess.Popen([sys.executable,'-m','meettrace_backend.audio.worker',str(source),str(output),str(max_duration),str(max_output_bytes),str(os.getpid())],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=flags)
        job=WindowsJob(process,512*1024*1024)
        deadline=time.monotonic()+timeout
        while process.poll() is None:
            if stop.wait(.05) or time.monotonic()>deadline:
                process.terminate()
                raise AudioFailure('audio_decode_failed')
        raw=process.stdout.read(8193)
        if len(raw)>8192:raise AudioFailure('audio_decode_failed')
        try:message=json.loads(raw)
        except (ValueError,UnicodeError):raise AudioFailure('audio_decode_failed') from None
        if process.returncode!=0 or not message.get('ok'):
            code=message.get('code')
            raise AudioFailure(code if code in ('unsupported_audio','duration_exceeded','audio_decode_failed') else 'audio_decode_failed')
        return PreparedAudio.model_validate(message['audio'])
    except AudioFailure:raise
    except Exception:raise AudioFailure('audio_decode_failed') from None
    finally:
        if process is not None:
            if process.poll() is None:process.terminate()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            if process.stdout:process.stdout.close()
        if job is not None:job.close()
