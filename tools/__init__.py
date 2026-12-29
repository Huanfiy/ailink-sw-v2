"""Common process boundary for Python tasks launched by run.sh."""

from contextlib import contextmanager
import signal
import subprocess
import sys


@contextmanager
def task():
    # Let the hardware context managers release pins and ports on termination.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        yield sys.argv[1:]
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f'ailink: {exc}')
