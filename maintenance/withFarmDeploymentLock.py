#!/usr/bin/env python3
"""Opt-in deployment lock shared with CrawlerBurstProtection on dialectica."""
import fcntl
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys

CACHE = Path("/home/users/webmaster/.cache")
LOCK_DIR = CACHE / "wikidebates-deploy-staging"
LOCK_NAME = ".farm-git-deploy.lock"


def require_private_directory(path, mode=None):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise PermissionError("Invalid private directory ownership or type")
    if mode is not None and stat.S_IMODE(info.st_mode) != mode:
        raise PermissionError("Deployment lock directory must have mode 0700")


def acquire_lock(directory):
    require_private_directory(directory, 0o700)
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory_fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError("Invalid private deployment lock directory")
        fd = os.open(LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=directory_fd)
    finally:
        os.close(directory_fd)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise PermissionError("Invalid private deployment lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


def run_locked(directory, command):
    fd = acquire_lock(directory)
    try:
        # Keep the lock in the wrapper and in the child across exec. Never
        # unlink it: all cooperating deployers must lock the same inode.
        result = subprocess.run(command, pass_fds=(fd,))
        return result.returncode if result.returncode >= 0 else 128 - result.returncode
    finally:
        os.close(fd)


def main():
    if len(sys.argv) < 3 or sys.argv[1] != "--":
        print("Usage: python3 maintenance/withFarmDeploymentLock.py -- COMMAND [ARG ...]", file=sys.stderr)
        return 2
    if pwd.getpwuid(os.geteuid()).pw_name != "webmaster":
        print("Run as webmaster, never root.", file=sys.stderr)
        return 2
    try:
        require_private_directory(CACHE)
        LOCK_DIR.mkdir(mode=0o700, exist_ok=True)
        return run_locked(LOCK_DIR, sys.argv[2:])
    except BlockingIOError:
        print("Another farm deployment holds the shared lock; no command executed.", file=sys.stderr)
        return 75
    except OSError:
        print("Invalid deployment lock or command; inspect permissions and retry without force.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
