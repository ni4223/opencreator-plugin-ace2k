"""Run a job that goes on when the SSH connection is lost, and watch it from any window.

The job writes to a log file and holds two locks while it lives: one on this program's folder
("the command is in use") and one on its log ("this run goes on"). The kernel drops both when the
job ends in any way, so nothing is left to clean up.
"""

import contextlib
import fcntl
import os
import sys
import time
import traceback


def lock(path):
    """Lock a file or folder and return its open handle, or None when it's locked already."""
    handle = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(handle)
        return None
    return handle


def running_log(logs):
    """The log of the run that goes on now, or None."""
    for log in logs.glob("*-run.log"):
        handle = lock(log)
        if handle is None:
            return log
        os.close(handle)
    return None


def start(job, log):
    """Run job(log's lock) in a process of its own, away from this terminal."""
    log.touch()
    handle = lock(log)
    sys.stdout.flush()
    if os.fork():
        os.close(handle)
        return
    status = 1
    try:
        os.setsid()  # what ends with the SSH session no longer reaches it
        out = os.open(log, os.O_WRONLY | os.O_APPEND)
        nothing = os.open(os.devnull, os.O_RDONLY)
        for source, target in ((nothing, 0), (out, 1), (out, 2)):
            os.dup2(source, target)
        sys.stdout = os.fdopen(1, "w", buffering=1, encoding="utf-8", closefd=False)
        sys.stderr = sys.stdout
        job(handle)
        status = 0
    except BaseException:
        traceback.print_exc()
    finally:
        with contextlib.suppress(OSError):
            sys.stdout.flush()
        os._exit(status)


def watch(log, pause=0.3):
    """Show log until its run ends. Return its last line."""
    with log.open(encoding="utf-8", errors="replace") as f:
        while True:
            handle = lock(log)  # before the read: what is written before the end is still shown
            text = f.read()
            if text:
                print(text, end="", flush=True)
            if handle is not None:
                os.close(handle)
                break
            time.sleep(pause)
    lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    return lines[-1] if lines else ""
