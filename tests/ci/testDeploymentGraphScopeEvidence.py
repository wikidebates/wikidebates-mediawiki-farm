"""Real temporary Git repositories and private receipt directories; no wiki."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope
import graphScopeEvidence as evidence
from testDeploymentGraphScopeContinuity import BASE, CONTRACTS, receipt


def write_private(path, data):
	path.write_bytes(data)
	path.chmod(0o600)


def materialize(root, record):
	folder = root / record.name
	folder.mkdir(mode=0o700)
	write_private(folder / "original.php", record.original)
	write_private(folder / "prepared.json", json.dumps(record.prepared).encode())
	write_private(folder / "committed.json", json.dumps(record.committed).encode())
	return folder


class ReceiptInventoryTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.root.chmod(0o700)
		self.initial = receipt(BASE, new=CONTRACTS[0])
		self.first = receipt(BASE + scope.line(CONTRACTS[0]), old=CONTRACTS[0],
			new=CONTRACTS[1], release=("2" * 40, "b" * 40))
		self.activation = materialize(self.root, self.initial)
		self.rebind = materialize(self.root, self.first)

	def load(self):
		return evidence.load_history(self.root, "fr")

	def reject(self, reason):
		with self.assertRaisesRegex(scope.Refused, "^" + reason + "$"):
			self.load()

	def test_actual_private_bytes_and_legacy_fields(self):
		(self.root / "unrelated").mkdir()
		other = receipt(BASE, new=CONTRACTS[4], lang="en")
		materialize(self.root, other)
		# Other-language recovery is a separate operation.
		(self.root / other.name / "committed.json").unlink()
		initial, history = self.load()
		self.assertEqual(initial, self.initial)
		self.assertEqual(history, (self.first,))
		self.assertNotIn("wgExample", repr(history))

	def test_missing_or_uncommitted_receipt_never_skipped(self):
		(self.rebind / "committed.json").unlink()
		self.reject("RECEIPT_INCOMPLETE_OR_RESTORED")

	def test_restored_or_interrupted_candidate_never_skipped(self):
		for name in ("restored.json", "candidate.php", "restore.php"):
			with self.subTest(name=name):
				write_private(self.rebind / name, b"{}")
				self.reject("RECEIPT_INCOMPLETE_OR_RESTORED")
				(self.rebind / name).unlink()

	def test_unsupported_reserved_name_and_limit(self):
		bad = self.root / "scope-rebind-v2-unknown-fr"
		bad.mkdir(mode=0o700)
		self.reject("HISTORY_NAME")
		bad.rmdir()
		with patch.object(evidence, "MAX_HISTORY", 0):
			self.reject("HISTORY_LIMIT")
		with patch.object(evidence, "MAX_STATE_ENTRIES", 1):
			self.reject("PRIVATE_INVENTORY_LIMIT")

	def test_reject_incomplete_activation(self):
		(self.activation / "committed.json").unlink()
		self.reject("RECEIPT_INCOMPLETE_OR_RESTORED")

	def test_private_root_and_receipt_permissions(self):
		self.root.chmod(0o755)
		self.reject("PRIVATE_DIRECTORY")
		self.root.chmod(0o700)
		self.rebind.chmod(0o750)
		self.reject("PRIVATE_DIRECTORY")

	def test_private_file_permissions_and_hardlinks(self):
		file = self.rebind / "original.php"
		file.chmod(0o644)
		self.reject("PRIVATE_FILE")
		file.chmod(0o600)
		link = self.root / "hardlink"
		os.link(file, link)
		self.reject("PRIVATE_FILE")

	def test_symlink_root_directory_and_file(self):
		link = self.root / "state-link"
		link.symlink_to(self.root, target_is_directory=True)
		with self.assertRaisesRegex(scope.Refused, "^EVIDENCE_PATH$"):
			evidence.load_history(link, "fr")
		moved = self.root / "moved"
		self.rebind.rename(moved)
		self.rebind.symlink_to(moved, target_is_directory=True)
		self.reject("PRIVATE_EVIDENCE_UNAVAILABLE")
		self.rebind.unlink()
		moved.rename(self.rebind)
		file = self.rebind / "original.php"
		file.unlink()
		file.symlink_to(self.activation / "original.php")
		self.reject("PRIVATE_EVIDENCE_UNAVAILABLE")

	def test_fifo_and_oversize_file_refused_without_blocking(self):
		file = self.rebind / "original.php"
		file.unlink()
		os.mkfifo(file, 0o600)
		self.reject("PRIVATE_FILE")
		file.unlink()
		write_private(file, b"x" * (scope.MAX_CONFIG + 1))
		self.reject("PRIVATE_FILE")

	def test_duplicate_json_key_bad_shape_and_tampered_backup(self):
		file = self.rebind / "prepared.json"
		record = json.dumps(self.first.prepared).encode()
		write_private(file, b'{"language":"fr",' + record[1:])
		self.reject("RECEIPT_DUPLICATE_KEY")
		write_private(file, b"not-json")
		self.reject("RECEIPT_JSON")
		write_private(file, json.dumps(self.first.prepared | {"mode": True}).encode())
		self.reject("RECEIPT_SHAPE")
		write_private(file, record)
		write_private(self.rebind / "original.php", self.first.original + b"altered")
		self.reject("RECEIPT_NOT_COMMITTED")

	def test_changes_during_read_refused(self):
		original = evidence.json_record
		def changing(fd, name):
			result = original(fd, name)
			if name == "committed.json":
				file = self.activation / "new-entry"
				write_private(file, b"changed")
			return result
		with patch.object(evidence, "json_record", side_effect=changing):
			self.reject("PRIVATE_EVIDENCE_CHANGED")


GIT_TEST_ENV = {
	"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
	"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "Fixture",
	"GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_NAME": "Fixture",
	"GIT_COMMITTER_EMAIL": "fixture@example.invalid", "GIT_ALLOW_PROTOCOL": "",
}


def git(root, *args, allowed=(0,)):
	result = subprocess.run(["/usr/bin/git", "-C", str(root), *args],
		env=GIT_TEST_ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
		timeout=15, check=False)
	if result.returncode not in allowed:
		raise AssertionError(result.stderr.decode("utf-8", "replace"))
	return result


class RealGitTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.farm = self.root / "farm"
		self.core = self.farm / evidence.CORE_PATH
		self.core.mkdir(parents=True)
		for root in (self.farm, self.core):
			git(root, "init", "-q", "--initial-branch=main")
		self.a = self.advance("first")
		self.b = self.advance("second")
		self.c = self.advance("farm only", core=False)

	def head(self, root):
		return git(root, "rev-parse", "HEAD").stdout.decode().strip()

	def advance(self, message, *, core=True, pin=None):
		if core:
			git(self.core, "commit", "-q", "--allow-empty", "-m", message)
		core_sha = self.head(self.core) if pin is None else pin
		git(self.farm, "update-index", "--add", "--cacheinfo",
			"160000," + core_sha + "," + evidence.CORE_PATH)
		git(self.farm, "commit", "-q", "--allow-empty", "-m", message)
		return self.head(self.farm), core_sha

	def test_actual_ancestry_and_gitlinks_farm_only(self):
		prove = evidence.GitHistory(self.farm)
		self.assertTrue(prove(self.a, self.b))
		self.assertTrue(prove(self.b, self.c))
		self.assertTrue(prove(self.a, self.c))
		self.assertFalse(prove(self.c, self.a))
		self.assertFalse(prove(self.b, self.b))
		with self.assertRaisesRegex(scope.Refused, "^GITLINK_MISMATCH$"):
			prove(self.a, (self.b[0], self.a[1]))
		with self.assertRaisesRegex(scope.Refused, "^GITLINK_MISMATCH$"):
			prove((self.a[0], self.b[1]), self.b)

	def test_farm_advances_but_core_rewinds(self):
		bad = self.advance("rewind core", core=False, pin=self.a[1])
		self.assertFalse(evidence.GitHistory(self.farm)(self.c, bad))

	def test_replace_refs_do_not_forge_ancestry(self):
		git(self.farm, "checkout", "-q", "--detach", self.a[0])
		fork = self.advance("fork", core=False, pin=self.b[1])
		prove = evidence.GitHistory(self.farm)
		self.assertFalse(prove(self.b, fork))
		git(self.farm, "replace", "--graft", fork[0], self.b[0])
		self.assertEqual(git(self.farm, "merge-base", "--is-ancestor",
			self.b[0], fork[0]).returncode, 0)
		self.assertFalse(prove(self.b, fork))

	def test_grafts_do_not_forge_ancestry(self):
		git(self.farm, "checkout", "-q", "--detach", self.a[0])
		fork = self.advance("fork", core=False, pin=self.b[1])
		(self.farm / ".git/info/grafts").write_text(fork[0] + " " + self.b[0] + "\n")
		self.assertEqual(git(self.farm, "merge-base", "--is-ancestor",
			self.b[0], fork[0]).returncode, 0)
		self.assertFalse(evidence.GitHistory(self.farm)(self.b, fork))

	def test_inherited_git_overrides_ignored(self):
		with patch.dict(os.environ, {"GIT_DIR": str(self.core / ".git"),
				"GIT_WORK_TREE": str(self.core), "GIT_CONFIG_COUNT": "1",
				"GIT_CONFIG_KEY_0": "remote.untrusted.promisor", "GIT_CONFIG_VALUE_0": "true"}):
			self.assertTrue(evidence.GitHistory(self.farm)(self.a, self.b))

	def test_reject_missing_objects_and_noncommit_objects(self):
		prove = evidence.GitHistory(self.farm)
		with self.assertRaisesRegex(scope.Refused, "^GIT_EVIDENCE_UNAVAILABLE$"):
			prove.verify_pair(("f" * 40, self.b[1]))
		tree = git(self.farm, "rev-parse", self.a[0] + "^{tree}").stdout.decode().strip()
		with self.assertRaisesRegex(scope.Refused, "^GIT_NOT_COMMIT$"):
			prove.verify_pair((tree, self.a[1]))

	def test_reject_shallow_and_promisor_repositories(self):
		git(self.core, "config", "remote.origin.promisor", "true")
		with self.assertRaisesRegex(scope.Refused, "^GIT_PARTIAL_HISTORY$"):
			evidence.GitHistory(self.farm)
		git(self.core, "config", "--unset", "remote.origin.promisor")
		(self.core / ".git/shallow").write_text(self.b[1] + "\n")
		with self.assertRaisesRegex(scope.Refused, "^GIT_SHALLOW_HISTORY$"):
			evidence.GitHistory(self.farm)

	def test_reject_nested_directory_that_is_not_its_own_repository(self):
		(self.core / ".git").rename(self.root / "core-git")
		with self.assertRaisesRegex(scope.Refused, "^GIT_REPOSITORY_ROOT$"):
			evidence.GitHistory(self.farm)

	def test_load_real_receipts_and_plan_with_actual_git(self):
		state = self.root / "state"
		state.mkdir(mode=0o700)
		materialize(state, receipt(BASE, new=CONTRACTS[0]))
		config = BASE + scope.line(CONTRACTS[0])
		materialize(state, receipt(config, old=CONTRACTS[0], new=CONTRACTS[1], release=self.b))
		config = BASE + scope.line(CONTRACTS[1])
		activation, history = evidence.load_history(state, "fr")
		plan = scope.plan_rotation(lang="fr", activation=activation, activation_pair=self.a,
			receipts=history, predecessor=self.b, next_release=self.c,
			reader_contract=CONTRACTS[1], scope_value=CONTRACTS[1], next_contract=CONTRACTS[2],
			configuration=config, expected_before_sha256=scope.digest(config),
			verify_successor=evidence.GitHistory(self.farm))
		self.assertEqual(plan.candidate, BASE + scope.line(CONTRACTS[2]))
		self.assertEqual(plan.prior_rebinds, 1)
		self.assertEqual(plan.successor, self.c)


if __name__ == "__main__":
	unittest.main()
