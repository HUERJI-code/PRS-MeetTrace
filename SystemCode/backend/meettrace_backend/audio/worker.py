"""Worker limits also apply when the parent exits while decoding."""
import os
import signal
import sys

if os.name=='posix':
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,512*1024*1024))
    resource.setrlimit(resource.RLIMIT_FSIZE,(115200044,115200044))
    resource.setrlimit(resource.RLIMIT_CPU,(125,125))
    if sys.platform.startswith('linux'):
        import ctypes
        ctypes.CDLL(None).prctl(1,signal.SIGKILL)
        if os.getppid()!=int(sys.argv[5]):raise SystemExit(1)

from .decoder import main
raise SystemExit(main())
