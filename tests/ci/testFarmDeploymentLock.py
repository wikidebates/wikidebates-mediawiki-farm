"""Verify the common farm lock, including compatibility with flock."""
import importlib.util
import os
from pathlib import Path
import subprocess
import time
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "maintenance" / "withFarmDeploymentLock.py"
spec = importlib.util.spec_from_file_location("farm_lock", SOURCE)
lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lock)


class DeploymentLockTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.directory = Path(self.temp.name)
		self.path = self.directory / lock.LOCK_NAME

	def test_existing_flock_blocks_wrapper(self):
		process = subprocess.Popen(["flock", "-n", str(self.path), sys.executable, "-c",
									"import time; print('ready', flush=True); time.sleep(20)"],
								   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
		try:
			self.assertEqual(process.stdout.readline().strip(), "ready")
			self.path.chmod(0o600)
			with self.assertRaises(BlockingIOError):
				lock.acquire_lock(self.directory)
		finally:
			process.terminate()
			process.communicate(timeout=25)

	def test_lock_blocks_other_deployers_and_releases(self):
		fd = lock.acquire_lock(self.directory)
		try:
			with self.assertRaises(BlockingIOError):
				lock.acquire_lock(self.directory)
			self.assertNotEqual(subprocess.run(["flock", "-n", str(self.path), "true"]).returncode, 0)
		finally:
			os.close(fd)
		self.assertEqual(subprocess.run(["flock", "-n", str(self.path), "true"]).returncode, 0)
		self.assertTrue(self.path.is_file())

	def test_shared_maintenance_excludes_deployment(self):
		first = lock.acquire_lock(self.directory, shared=True)
		try:
			second = lock.acquire_lock(self.directory, shared=True)
			try:
				with self.assertRaises(BlockingIOError):
					lock.acquire_lock(self.directory)
			finally:
				os.close(second)
		finally:
			os.close(first)
		exclusive = lock.acquire_lock(self.directory)
		try:
			with self.assertRaises(BlockingIOError):
				lock.acquire_lock(self.directory, shared=True)
		finally:
			os.close(exclusive)

	def test_bounded_wait_and_release(self):
		process = subprocess.Popen([sys.executable, "-c",
			"import runpy,sys,os,time; m=runpy.run_path(sys.argv[1]); "
			"from pathlib import Path; fd=m['acquire_lock'](Path(sys.argv[2])); "
			"print('ready',flush=True); time.sleep(.3); os.close(fd)",
			str(SOURCE), str(self.directory)], stdout=subprocess.PIPE, text=True)
		try:
			self.assertEqual(process.stdout.readline().strip(), "ready")
			fd = lock.acquire_lock(self.directory, shared=True, wait_seconds=3)
			os.close(fd)
			self.assertEqual(process.wait(timeout=3), 0)
		finally:
			if process.poll() is None:
				process.terminate()
			process.communicate(timeout=3)
		fd = lock.acquire_lock(self.directory)
		try:
			start = time.monotonic()
			with self.assertRaises(BlockingIOError):
				lock.acquire_lock(self.directory, shared=True, wait_seconds=1)
			self.assertGreaterEqual(time.monotonic() - start, .9)
		finally:
			os.close(fd)

	def test_waiting_deployment_allows_campaign_cache_dependency(self):
		reader = lock.acquire_lock(self.directory, shared=True)
		# Three independent open descriptions: campaign, waiting deployment
		# and the cache worker needed by the campaign before it can finish.
		process = subprocess.Popen([sys.executable, "-c",
			"""import runpy, sys, os
from pathlib import Path
m = runpy.run_path(sys.argv[1])
g = m["acquire_lock"].__globals__
retry = g["retry_before"]
def signal_wait(deadline):
	if not getattr(signal_wait, "sent", False):
		print("waiting", flush=True)
		signal_wait.sent = True
	return retry(deadline)
g["retry_before"] = signal_wait
fd = m["acquire_lock"](Path(sys.argv[2]), wait_seconds=5)
print("deployed", flush=True)
os.close(fd)
""",
			str(SOURCE), str(self.directory)], stdout=subprocess.PIPE, text=True)
		try:
			self.assertEqual(process.stdout.readline().strip(), "waiting")
			worker = subprocess.run([sys.executable, "-c",
				"import runpy,sys,os; from pathlib import Path; "
				"m=runpy.run_path(sys.argv[1]); "
				"fd=m['acquire_lock'](Path(sys.argv[2]),shared=True); "
				"print('proof'); os.close(fd)",
				str(SOURCE), str(self.directory)], capture_output=True, text=True, timeout=3)
			self.assertEqual(worker.returncode, 0, worker.stderr)
			self.assertEqual(worker.stdout.strip(), "proof")
			self.assertIsNone(process.poll())
		finally:
			os.close(reader)
			try:
				output, _ = process.communicate(timeout=6)
			except subprocess.TimeoutExpired:
				process.kill()
				process.communicate()
				raise
		self.assertEqual(process.returncode, 0)
		self.assertEqual(output.strip(), "deployed")

	def test_timed_out_deployment_does_not_block_future_work(self):
		reader = lock.acquire_lock(self.directory, shared=True)
		try:
			with self.assertRaises(BlockingIOError):
				lock.acquire_lock(self.directory, wait_seconds=1)
			os.close(lock.acquire_lock(self.directory, shared=True))
		finally:
			os.close(reader)
		os.close(lock.acquire_lock(self.directory))

	def test_legacy_admission_inode_is_ignored_and_preserved(self):
		admission = self.directory / ".farm-git-deploy-admission.lock"
		admission.touch(mode=0o600)
		fd = os.open(admission, os.O_RDWR)
		try:
			lock.fcntl.flock(fd, lock.fcntl.LOCK_EX | lock.fcntl.LOCK_NB)
			os.close(lock.acquire_lock(self.directory, shared=True))
			os.close(lock.acquire_lock(self.directory))
			self.assertEqual(admission.stat().st_ino, os.fstat(fd).st_ino)
		finally:
			os.close(fd)

	def test_inherited_lock_preserves_exclusive_mode(self):
		command = [sys.executable, "-c",
			"import os,runpy,sys,subprocess; from pathlib import Path; "
			"m=runpy.run_path(sys.argv[1]); "
			"fd=m['validate_inherited_lock'](Path(sys.argv[2]), "
			"os.environ[m['LOCK_FD_ENV']], os.environ[m['LOCK_MODE_ENV']]); "
			"sys.exit(0 if fd>=3 and subprocess.run(['flock','-sn',sys.argv[3],'true']).returncode else 1)",
			str(SOURCE), str(self.directory), str(self.path)]
		self.assertEqual(lock.run_locked(self.directory, command), 0)

	def test_inherited_lock_rejects_unrelated_or_closed_descriptor(self):
		initial = lock.acquire_lock(self.directory)
		os.close(initial)
		fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
		try:
			with self.assertRaises(PermissionError):
				lock.validate_inherited_lock(self.directory, str(fd), "exclusive")
		finally:
			os.close(fd)
		with self.assertRaises(PermissionError):
			lock.validate_inherited_lock(self.directory, "0", "shared")
		fd = lock.acquire_lock(self.directory)
		try:
			with self.assertRaises(PermissionError):
				lock.validate_inherited_lock(self.directory, str(fd), "wrong")
			self.assertEqual(lock.validate_inherited_lock(self.directory, str(fd), "exclusive"), fd)
		finally:
			os.close(fd)

	def test_command_exit_status_and_held_lock(self):
		command = [sys.executable, "-c",
				   "import subprocess,sys; sys.exit(7 if subprocess.run(['flock','-n',sys.argv[1],'true']).returncode else 1)",
				   str(self.path)]
		self.assertEqual(lock.run_locked(self.directory, command), 7)

	def test_symlink_and_insecure_mode_refused(self):
		other = self.directory / "other"
		other.write_text("unchanged")
		self.path.symlink_to(other)
		with self.assertRaises(OSError):
			lock.acquire_lock(self.directory)
		self.assertEqual(other.read_text(), "unchanged")
		self.path.unlink()
		self.path.touch(mode=0o644)
		with self.assertRaises(PermissionError):
			lock.acquire_lock(self.directory)

	def test_insecure_directory_refused(self):
		self.directory.chmod(0o755)
		with self.assertRaises(PermissionError):
			lock.acquire_lock(self.directory)
		self.assertFalse(self.path.exists())


if __name__ == "__main__":
	unittest.main()
