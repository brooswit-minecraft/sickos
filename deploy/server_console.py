#!/usr/bin/python3
"""Private, unprivileged Minecraft stdin console for one systemd service.

Install root-owned; run as the selected Sickos runtime user, never as root.
No arbitrary command interface and no network listener. ExecStop waits on
MAINPID before systemd can signal the service's remaining processes.
"""
import argparse
import contextlib
import os
from pathlib import Path
import select
import stat
import sys

ENVIRONMENTS = ("staging", "production")
FIFO = "console.fifo"
STOP_WAIT_SECONDS = 270


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextlib.contextmanager
def open_runtime(directory):
    require(os.geteuid() != 0, "console must run as the unprivileged game user")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                "console runtime directory must belong to the game user and be mode 0700")
        yield fd
    finally:
        os.close(fd)


@contextlib.contextmanager
def open_fifo(directory_fd, flags):
    fd = os.open(FIFO, flags | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory_fd)
    try:
        info = os.fstat(fd)
        require(stat.S_ISFIFO(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600, "unsafe console FIFO")
        yield fd
    finally:
        os.close(fd)


def start_console(directory, argv=("/usr/bin/bash", "run.sh", "nogui")):
    """The inherited read/write fd keeps stdin open without an auxiliary writer.

    No shell background job or separate privileged process; the wrapper execs
    the normal packaged startup script, which waits for its Java child.
    """
    with open_runtime(directory) as runtime:
        os.mkfifo(FIFO, 0o600, dir_fd=runtime)
        with open_fifo(runtime, os.O_RDWR) as fifo:
            os.dup2(fifo, 0, inheritable=True)
    os.execv(argv[0], argv)


def stop_console(directory, pid, wait_seconds=STOP_WAIT_SECONDS):
    """Send exactly the normal Minecraft stop command, then wait for MAINPID.

    A pidfd binds to the actual process even if its numeric PID is reused.
    Non-blocking FIFO open/write avoids hanging if the console is gone.
    Failure is deliberate: the receiver retains its recovery marker.
    """
    require(pid > 1, "missing service main PID")
    with open_runtime(directory) as runtime:
        pidfd = os.pidfd_open(pid)
        try:
            poller = select.poll()
            poller.register(pidfd, select.POLLIN)
            require(not poller.poll(0), "service exited before console stop")
            with open_fifo(runtime, os.O_WRONLY | os.O_NONBLOCK) as fifo:
                require(os.write(fifo, b"stop\n") == 5, "could not send complete console stop")
            # This must be synchronous: systemd may otherwise follow ExecStop
            # with SIGTERM while Java is still saving the world.
            require(poller.poll(int(wait_seconds * 1000)), "console stop timed out; inspect service and recovery marker")
        finally:
            os.close(pidfd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop"))
    parser.add_argument("environment", choices=ENVIRONMENTS)
    parser.add_argument("mainpid", type=int, nargs="?")
    args = parser.parse_args()
    directory = Path("/run") / ("sickos-" + args.environment + "-console")
    try:
        if args.action == "start":
            require(args.mainpid is None, "start accepts no PID")
            start_console(directory)
        else:
            require(args.mainpid is not None, "ExecStop requires MAINPID")
            stop_console(directory, args.mainpid)
    except (OSError, RuntimeError) as exc:
        print(f"Sickos console: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
