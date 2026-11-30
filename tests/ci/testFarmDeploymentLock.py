"""Verify the common farm lock, including compatibility with flock."""
import importlib.util
import os
from pathlib import Path
import subprocess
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
