"""Small helpers shared by the Monitor's two local terminals (the host shell and the container shell).

They exist because a terminal is attached to a program the Monitor does not control: that program may stop reading its input,
ignore a hang-up, or leave background jobs behind, and none of that may be allowed to stall the server for everyone else.
"""
import sys
import fcntl
import os
import select
import signal
import time


def set_nonblocking(fd):
    """Never let a write to this PTY block the server (all terminals share one event loop)."""
    fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) | os.O_NONBLOCK)


def write_all(fd, data, timeout=2.0):
    """Write `data` to a non-blocking PTY master, waiting at most `timeout` seconds in total.

    A program that is not reading its input (a raw-mode editor, `top`, a busy server) lets the kernel buffer fill; a blocking write
    would then freeze the whole Monitor. Returns the number of bytes accepted, which is less than len(data) when the program did not
    read in time (the rest is dropped). Raises OSError if the terminal has ended.
    """
    view, sent, deadline = memoryview(data), 0, time.monotonic() + timeout
    while view:
        try:
            count = os.write(fd, view)
        except BlockingIOError:
            if time.monotonic() >= deadline:
                break
            select.select([], [fd], [], 0.05)           # cooperative under gevent's monkey patching
            continue
        view, sent = view[count:], sent + count
    return sent


def hangup(pid, sleep=time.sleep, grace=1.5):
    """End a terminal's process group and reap it without blocking the event loop.

    The group gets SIGHUP first: bash then forwards it to its background jobs (`sleep 300 &`, a dev server), which a straight SIGKILL
    would orphan and leave running. Only a shell that ignores the hang-up is forced. `pid` must be the session/group leader, which
    is what pty.fork() and a start_new_session child are. Returns True once the process has been reaped.
    """
    reaped = False
    for sig, wait in ((signal.SIGHUP, grace), (signal.SIGKILL, None)):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        waited = 0.0
        while not reaped:
            try:
                reaped = bool(os.waitpid(pid, os.WNOHANG)[0])
            except ChildProcessError:
                reaped = True
            if reaped or (wait is not None and waited >= wait):
                break
            sleep(0.02)
            waited += 0.02
        if reaped:
            break
    try:
        os.killpg(pid, signal.SIGKILL)                   # sweep anything left in the group
    except (ProcessLookupError, PermissionError):
        pass
    return reaped


def terminal_runtime():
    """(ok, reason): whether this process can host the browser terminal. Its Socket.IO session and the shell live in ONE process
    and need a worker that keeps WebSockets open, i.e. gunicorn started with this repo's gunicorn.conf.py (one gevent-websocket
    worker). Started like an ordinary Python app ("--workers N --worker-class sync", what ATS did before it honoured an app's own
    gunicorn.conf.py) the terminal fails with "400 Invalid session"; this says why instead."""
    if 'gunicorn.workers.base' not in sys.modules:
        return True, ''                       # the development server (python app.py) or a test client
    how = 'Start it with its own configuration: gunicorn --config gunicorn.conf.py app:app. ATS does that by itself from this ' \
          'version on: update ATS on this server, then use Pull & restart on the Monitor service.'
    if 'gunicorn.workers.ggevent' not in sys.modules:
        kind = 'sync' if 'gunicorn.workers.sync' in sys.modules else 'gthread' if 'gunicorn.workers.gthread' in sys.modules else 'non-gevent'
        return False, f'The Monitor is running with gunicorn {kind} workers, which cannot keep the terminal connection open. ' + how
    try:
        import psutil
        workers = len(psutil.Process(os.getppid()).children())
    except Exception:
        workers = 1
    if workers > 1:
        return False, f'The Monitor is running {workers} gunicorn workers; the terminal needs exactly one, because the shell lives in one process. ' + how
    return True, ''
