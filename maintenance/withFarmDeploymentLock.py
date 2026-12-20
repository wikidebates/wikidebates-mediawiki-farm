#!/usr/bin/env python3
"""Opt-in deployment lock shared with CrawlerBurstProtection on dialectica."""
import argparse
import fcntl
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import time

CACHE = Path("/home/users/webmaster/.cache")
LOCK_DIR = CACHE / "wikidebates-deploy-staging"
LOCK_NAME = ".farm-git-deploy.lock"
ADMISSION_NAME = ".farm-git-deploy-admission.lock"
MAX_WAIT_SECONDS = 1800
LOCK_FD_ENV = "WD_FARM_DEPLOY_LOCK_FD"
LOCK_MODE_ENV = "WD_FARM_DEPLOY_LOCK_MODE"


def require_private_directory(path, mode=None):
	info = path.lstat()
	if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
		raise PermissionError("Invalid private directory ownership or type")
	if mode is not None and stat.S_IMODE(info.st_mode) != mode:
		raise PermissionError("Deployment lock directory must have mode 0700")


def open_private_lock(directory, name):
	require_private_directory(directory, 0o700)
	directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
	try:
		info = os.fstat(directory_fd)
		if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
			raise PermissionError("Invalid private deployment lock directory")
		fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
				  0o600, dir_fd=directory_fd)
	finally:
		os.close(directory_fd)
	try:
		info = os.fstat(fd)
		if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
				or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
			raise PermissionError("Invalid private deployment lock")
		return fd
	except BaseException:
		os.close(fd)
		raise


def retry_before(deadline):
	remaining = deadline - time.monotonic()
	if remaining <= 0:
		return False
	time.sleep(min(remaining, 0.1))
	return True


def acquire_lock(directory, shared=False, wait_seconds=0):
	if type(wait_seconds) is not int or not 0 <= wait_seconds <= MAX_WAIT_SECONDS:
		raise ValueError("Deployment lock wait must be 0–1800 seconds")
	deadline = time.monotonic() + wait_seconds
	# Keep the existing Farm inode as the authority for mutual exclusion.
	# The admission lock only prevents new shared holders from entering while
	# an exclusive requester drains existing holders. Neither inode is removed.
	# A crash or timeout releases admission automatically via the kernel.
	admission = open_private_lock(directory, ADMISSION_NAME)
	try:
		fd = open_private_lock(directory, LOCK_NAME)
		try:
			if not shared:
				while True:
					try:
						fcntl.flock(admission, fcntl.LOCK_EX | fcntl.LOCK_NB)
						break
					except BlockingIOError:
						if not retry_before(deadline):
							raise
				while True:
					try:
						fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
						return fd
					except BlockingIOError:
						if not retry_before(deadline):
							raise
			while True:
				try:
					fcntl.flock(admission, fcntl.LOCK_SH | fcntl.LOCK_NB)
					try:
						fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
						return fd
					finally:
						# Never wait for the Farm lock while holding shared
						# admission: a waiting deployer must be able to enter.
						fcntl.flock(admission, fcntl.LOCK_UN)
				except BlockingIOError:
					if not retry_before(deadline):
						raise
		except BaseException:
			os.close(fd)
			raise
	finally:
		os.close(admission)


def validate_inherited_lock(directory, value, mode):
	"""Reuse the actual open lock description, never an unverified path or flag."""
	if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", value):
		raise PermissionError("Invalid inherited deployment lock descriptor")
	fd = int(value)
	if fd < 3 or mode not in ("shared", "exclusive"):
		raise PermissionError("Invalid inherited deployment lock mode")
	require_private_directory(directory, 0o700)
	directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
	try:
		parent = os.fstat(directory_fd)
		named = os.stat(LOCK_NAME, dir_fd=directory_fd, follow_symlinks=False)
		actual = os.fstat(fd)
		if (parent.st_uid != os.geteuid() or stat.S_IMODE(parent.st_mode) != 0o700
				or not stat.S_ISREG(named.st_mode) or not stat.S_ISREG(actual.st_mode)
				or actual.st_uid != os.geteuid() or stat.S_IMODE(actual.st_mode) != 0o600
				or actual.st_nlink != 1
				or (named.st_dev, named.st_ino) != (actual.st_dev, actual.st_ino)):
			raise PermissionError("Inherited lock does not match the private deployment inode")
	finally:
		os.close(directory_fd)
	# Reacquire on the same inherited open description. A deployment
	# invoking maintenance retains its exclusive mode, never downgrades.
	fcntl.flock(fd, (fcntl.LOCK_SH if mode == "shared" else fcntl.LOCK_EX) | fcntl.LOCK_NB)
	return fd


def run_locked(directory, command, shared=False, wait_seconds=0):
	fd = acquire_lock(directory, shared, wait_seconds)
	try:
		# Keep the lock in the wrapper and in the child across exec. Never
		# unlink it: all cooperating deployers must lock the same inode.
		env = os.environ | {LOCK_FD_ENV: str(fd), LOCK_MODE_ENV: "shared" if shared else "exclusive"}
		result = subprocess.run(command, pass_fds=(fd,), env=env)
		return result.returncode if result.returncode >= 0 else 128 - result.returncode
	finally:
		os.close(fd)


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--shared", action="store_true", help="Shared maintenance lock, not for deployers")
	parser.add_argument("--wait", type=int, default=0, help="Bounded wait for the lock (0–1800 seconds)")
	if "--" not in sys.argv[1:]:
		parser.error("Expected -- COMMAND [ARG ...]")
	separator = sys.argv.index("--")
	options = parser.parse_args(sys.argv[1:separator])
	command = sys.argv[separator + 1:]
	if not command or not 0 <= options.wait <= MAX_WAIT_SECONDS:
		parser.error("Expected a command and a wait between 0 and 1800 seconds")
	if pwd.getpwuid(os.geteuid()).pw_name != "webmaster":
		print("Run as webmaster, never root.", file=sys.stderr)
		return 2
	try:
		require_private_directory(CACHE)
		LOCK_DIR.mkdir(mode=0o700, exist_ok=True)
		return run_locked(LOCK_DIR, command, options.shared, options.wait)
	except BlockingIOError:
		print("Farm deployment/maintenance lock busy; no command executed.", file=sys.stderr)
		return 75
	except OSError:
		print("Invalid deployment lock or command; inspect permissions and retry without force.", file=sys.stderr)
		return 2


if __name__ == "__main__":
	sys.exit(main())
