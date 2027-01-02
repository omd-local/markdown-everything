"""Offline transaction tests: synthetic bytes only, no installed app or notes."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/local_runtime_transaction.py"
spec = importlib.util.spec_from_file_location("local_runtime_transaction", SCRIPT)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RuntimeTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.target = self.root / "obsidian-1.2.3.asar"
        self.candidate = self.root / "candidate.bin"
        self.txn = self.root / "transaction"
        self.old, self.new = b"synthetic original\x00", b"synthetic replacement\xff"
        self.target.write_bytes(self.old)
        self.target.chmod(0o640)
        os.utime(self.target, ns=(1_600_000_000_000_000_000,) * 2)
        self.candidate.write_bytes(self.new)
        self.original = self.target.stat()

    def plan(self, **overrides):
        args = dict(target=self.target, candidate=self.candidate,
                    expected_old_sha256=digest(self.old), expected_new_sha256=digest(self.new),
                    version="1.2.3", transaction_dir=self.txn)
        args.update(overrides)
        return runtime.create_plan(**args)["plan_digest"]

    def apply(self, plan_digest):
        with mock.patch.object(runtime, "_probe_running_obsidian", return_value=[]):
            return runtime.apply_transaction(self.txn, plan_digest)

    def rollback(self, plan_digest):
        with mock.patch.object(runtime, "_probe_running_obsidian", return_value=[]):
            return runtime.rollback_transaction(self.txn, plan_digest)

    def assert_original_metadata(self):
        current = self.target.stat()
        self.assertEqual(stat.S_IMODE(current.st_mode), stat.S_IMODE(self.original.st_mode))
        self.assertEqual((current.st_uid, current.st_gid, current.st_mtime_ns),
                         (self.original.st_uid, self.original.st_gid, self.original.st_mtime_ns))

    def test_apply_rollback_idempotence_and_preserved_metadata(self):
        token = self.plan()
        self.assertEqual(runtime.transaction_status(self.txn)["current"], "old")
        self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.new)
        self.assert_original_metadata()
        self.assertEqual(self.apply(token)["journal_state"], "verified")
        self.rollback(token)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assert_original_metadata()
        self.assertEqual(self.rollback(token)["journal_state"], "rolled_back")
        self.assertNotEqual((self.txn / "backup.bin").stat().st_ino, self.target.stat().st_ino)

    def test_wrong_hash_version_and_newer_runtime_rejected(self):
        for kwargs in [{"expected_old_sha256": "0" * 64}, {"expected_new_sha256": "0" * 64},
                       {"version": "unknown"}, {"version": "1.2.4"}]:
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, OSError)):
                self.plan(**kwargs)
        newer = self.root / "obsidian-1.2.4.asar"
        newer.write_bytes(b"new release")
        with self.assertRaises(ValueError):
            self.plan()
        newer.unlink()
        token = self.plan()
        newer.write_bytes(b"new release")
        with self.assertRaises(ValueError):
            self.apply(token)
        status = runtime.transaction_status(self.txn)
        self.assertEqual(status["current"], "old")
        self.assertIn("newer", status["operation_blocker"])
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_unknown_version_sibling_rejected(self):
        (self.root / "obsidian-preview.asar").write_bytes(b"unknown release")
        with self.assertRaises(ValueError):
            self.plan()

    def test_digest_tampering_and_identity_change_rejected(self):
        token = self.plan()
        for bad in [None, "", "0" * 63, "0" * 64, 1]:
            for operation in [self.apply, self.rollback]:
                with self.subTest(digest=bad, operation=operation.__name__), self.assertRaises(ValueError):
                    operation(bad)
        replacement = self.root / "same-content.bin"
        replacement.write_bytes(self.old)
        os.replace(replacement, self.target)
        with self.assertRaises(ValueError):
            self.apply(token)

    def test_changed_candidate_and_target_hash_rejected(self):
        token = self.plan()
        self.candidate.write_bytes(b"changed candidate")
        with self.assertRaises(ValueError):
            self.apply(token)
        self.candidate.write_bytes(self.new)
        self.target.write_bytes(b"unknown current")
        with self.assertRaises(ValueError):
            self.rollback(token)
        self.assertEqual(runtime.transaction_status(self.txn)["current"], "unknown")

    def test_symlink_target_candidate_and_parent_rejected(self):
        for role in ["target", "candidate", "parent"]:
            with self.subTest(role=role):
                linked = self.root / ("link-" + role)
                linked.symlink_to(self.root if role == "parent" else getattr(self, role),
                                  target_is_directory=role == "parent")
                args = {"target": linked / self.target.name} if role == "parent" else {role: linked}
                with self.assertRaises((ValueError, OSError)):
                    self.plan(**args)

    def test_backup_symlink_corruption_and_metadata_rejected(self):
        token = self.plan()
        self.apply(token)
        backup = self.txn / "backup.bin"
        original = backup.read_bytes()
        backup.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.rollback(token)
        self.assertFalse(runtime.transaction_status(self.txn)["backup_valid"])
        backup.unlink()
        backup.symlink_to(self.candidate)
        with self.assertRaises((ValueError, OSError)):
            self.rollback(token)
        backup.unlink()
        backup.write_bytes(original)
        with self.assertRaises(ValueError):
            self.rollback(token)
        self.assertEqual(self.target.read_bytes(), self.new)

    def test_symlink_swap_after_plan_and_transaction_parent_link_rejected(self):
        token = self.plan()
        actual = self.root / "original.bin"
        self.target.rename(actual)
        self.target.symlink_to(actual)
        with self.assertRaises((ValueError, OSError)):
            self.apply(token)
        self.target.unlink()
        actual.rename(self.target)
        actual_txn = self.root / "moved-transaction"
        self.txn.rename(actual_txn)
        self.txn.symlink_to(actual_txn, target_is_directory=True)
        with self.assertRaises((ValueError, OSError)):
            self.rollback(token)

    def test_write_failure_stops_before_publication_and_preserves_existing_backup(self):
        token = self.plan()
        writer = runtime.write_payload
        def fail_backup(path, content, original, **kwargs):
            if Path(path) == self.txn / "backup.bin":
                raise OSError("synthetic disk write failure")
            return writer(path, content, original, **kwargs)
        with mock.patch.object(runtime, "write_payload", side_effect=fail_backup):
            with self.assertRaises(OSError):
                self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(runtime.transaction_status(self.txn)["journal_state"], "planned")
        backup = self.txn / "backup.bin"
        backup.write_bytes(b"pre-existing unrelated backup")
        with self.assertRaises(FileExistsError):
            self.apply(token)
        self.assertEqual(backup.read_bytes(), b"pre-existing unrelated backup")

    def test_fsync_failure_never_claims_prepared_or_overwrites_target(self):
        token = self.plan()
        fsync = runtime.os.fsync
        def fail_on_backup(descriptor):
            if os.fstat(descriptor).st_size == len(self.old):
                raise OSError("synthetic fsync failure")
            return fsync(descriptor)
        with mock.patch.object(runtime.os, "fsync", side_effect=fail_on_backup):
            with self.assertRaises(OSError):
                self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(runtime.transaction_status(self.txn)["journal_state"], "planned")

    def test_rollback_rejects_newer_version_and_unknown_current_bytes(self):
        token = self.plan()
        self.apply(token)
        newer = self.root / "obsidian-2.0.0.asar"
        newer.write_bytes(b"new release")
        with self.assertRaises(ValueError):
            self.rollback(token)
        newer.unlink()
        self.target.write_bytes(b"unknown current bytes")
        with self.assertRaises(ValueError):
            self.rollback(token)
        self.assertEqual(self.target.read_bytes(), b"unknown current bytes")

    def test_target_owner_nonregular_and_hardlinks_fail_closed(self):
        with mock.patch.object(runtime.os, "geteuid", return_value=self.target.stat().st_uid + 1):
            with self.assertRaises((ValueError, PermissionError)):
                self.plan()
        linked = self.root / "hardlink"
        os.link(self.target, linked)
        with self.assertRaises(ValueError):
            self.plan()
        linked.unlink()
        self.target.unlink()
        self.target.mkdir()
        with self.assertRaises(ValueError):
            self.plan()

    def test_read_only_metadata_inspection_captures_all_xattrs_and_acl_entries(self):
        outputs = ["com.example.synthetic\n", "01 02 ff\n", "-rw-r----- 1 1 1 10 synthetic\n 0: user:synthetic allow read\n"]
        with mock.patch.object(runtime.sys, "platform", "darwin"), mock.patch.object(runtime, "_inspection", side_effect=outputs) as inspect:
            result = runtime.security_snapshot(self.target)
        self.assertEqual(result["xattrs"], {"com.example.synthetic": {"sha256": digest(b"\x01\x02\xff"), "size": 3}})
        self.assertEqual(result["acl"], ["0: user:synthetic allow read"])
        self.assertEqual(inspect.call_args_list[1].args[0][:3], ["/usr/bin/xattr", "-px", "com.example.synthetic"])
        self.assertEqual(inspect.call_args_list[2].args[0][:2], ["/bin/ls", "-ldne"])

    def test_unavailable_or_unparseable_metadata_inspection_is_fail_closed(self):
        for outputs in [["bad attribute name\n"], ["-c\n"], ["", "unrecognized\n"], ["name\n", "not hex"]]:
            with self.subTest(outputs=outputs), mock.patch.object(runtime.sys, "platform", "darwin"), mock.patch.object(runtime, "_inspection", side_effect=outputs):
                with self.assertRaises(ValueError):
                    self.plan()
                self.assertFalse(self.txn.exists())
        with (
            mock.patch.object(runtime.sys, "platform", "darwin"),
            mock.patch.object(runtime, "_inspection", side_effect=ValueError("unavailable")),
        ):
            with self.assertRaises(ValueError):
                self.plan()
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_linux_attribute_inspection_failure_is_fail_closed(self):
        with (
            mock.patch.object(runtime.sys, "platform", "linux"),
            mock.patch.object(runtime.os, "listxattr", side_effect=OSError("synthetic attribute inspection failure"), create=True) as inspect,
            mock.patch.object(runtime.os, "getxattr", create=True) as read_value,
        ):
            with self.assertRaisesRegex(OSError, "synthetic attribute inspection failure"):
                self.plan()
            inspect.assert_called_once()
            read_value.assert_not_called()
        self.assertFalse(self.txn.exists())
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_nonzero_flags_and_unsupported_platform_are_rejected_without_mutation(self):
        flagged = mock.Mock(st_mode=stat.S_IFREG | 0o640, st_nlink=1,
                            st_uid=os.geteuid(), st_flags=1)
        with mock.patch.object(runtime, "directories"), mock.patch.object(runtime.os, "stat", return_value=flagged):
            with self.assertRaisesRegex(ValueError, "nonzero file flags"):
                runtime.security_snapshot(self.target)
        with mock.patch.object(runtime.sys, "platform", "unsupported"):
            with self.assertRaisesRegex(ValueError, "unsupported metadata platform"):
                self.plan()
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_native_metadata_copy_failure_preserves_original_and_removes_owned_backup(self):
        token = self.plan()
        with mock.patch.object(runtime, "_native_copy", side_effect=OSError("synthetic metadata copy failure")):
            with self.assertRaises(OSError):
                self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertFalse((self.txn / "backup.bin").exists())
        self.assertFalse(runtime.transaction_status(self.txn)["lock_exists"])

    def test_lost_copied_attributes_are_rejected_before_original_replacement(self):
        expected = {"xattrs": {"com.example.synthetic": {"sha256": digest(b"protected"), "size": 9}}, "acl": [], "flags": 0}
        def snapshot(path, directory_fd=None):
            return {"xattrs": {}, "acl": [], "flags": 0} if Path(path).name == "backup.bin" else expected
        with mock.patch.object(runtime, "security_snapshot", side_effect=snapshot):
            token = self.plan()
            with self.assertRaises(ValueError):
                self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertFalse((self.txn / "backup.bin").exists())

    def test_changed_security_metadata_after_plan_blocks_apply_and_is_visible_in_status(self):
        token = self.plan()
        altered = {"xattrs": {}, "acl": ["0: user:synthetic deny write"], "flags": 0}
        with mock.patch.object(runtime, "security_snapshot", return_value=altered):
            with self.assertRaises(ValueError):
                self.apply(token)
            status = runtime.transaction_status(self.txn)
            self.assertFalse(status["security_valid"])
            self.assertEqual(status["current"], "old")

    def test_same_target_lock_excludes_other_transaction_and_stale_is_not_cleared(self):
        token = self.plan()
        second = self.root / "transaction-two"
        second_token = self.plan(transaction_dir=second)
        with runtime.target_lock(runtime.load_plan(self.txn, token)), mock.patch.object(runtime, "_probe_running_obsidian", return_value=[]):
            with self.assertRaises(FileExistsError):
                runtime.apply_transaction(second, second_token)
        lock = Path(runtime.load_plan(self.txn, token)["lock"])
        lock.write_text("stale test lock")
        with self.assertRaises(FileExistsError):
            self.rollback(token)
        self.assertTrue(lock.exists())
        self.assertTrue(runtime.transaction_status(self.txn)["lock_exists"])

    def test_running_process_and_failed_ps_block_apply_and_rollback(self):
        token = self.plan()
        for operation in [runtime.apply_transaction, runtime.rollback_transaction]:
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(ValueError):
                    with mock.patch.object(runtime, "_probe_running_obsidian", return_value=["Obsidian Helper"]):
                        operation(self.txn, token)
                with mock.patch.object(runtime.subprocess, "run", side_effect=OSError("ps failed")):
                    with self.assertRaises(ValueError):
                        operation(self.txn, token)
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_process_probe_detects_helpers_and_rejects_empty_or_failed_output(self):
        for command in ["/Applications/Obsidian.app/Contents/MacOS/Obsidian",
                        "/Applications/Obsidian.app/Contents/Frameworks/Obsidian Helper (Renderer)",
                        "/Volumes/Test Drive/Renamed QA.app/Contents/MacOS/Obsidian",
                        "/Volumes/Test Drive/Renamed QA.app/Contents/MacOS/Obsidian Helper (GPU)",
                        "/usr/bin/obsidian", "Obsidian Helper"]:
            result = subprocess.CompletedProcess([], 0, "123 " + command + "\n", "")
            with mock.patch.object(runtime.subprocess, "run", return_value=result) as run:
                self.assertTrue(runtime._probe_running_obsidian())
                self.assertEqual(run.call_args.args[0], ["/bin/ps", "-axo", "pid=,comm="])
        for output, code, error in [("", 0, ""), ("unparseable", 0, ""),
                                    ("123 something\n", 1, ""), ("123 something\n", 0, "partial inspection")]:
            with mock.patch.object(runtime.subprocess, "run", return_value=subprocess.CompletedProcess([], code, output, error)):
                with self.assertRaises(ValueError):
                    runtime._probe_running_obsidian()

    def test_exception_before_and_after_target_replace_is_recoverable(self):
        token = self.plan()
        replace = runtime.os.replace
        for after in [False, True]:
            def fail(source, destination, **kwargs):
                if Path(destination).name == self.target.name:
                    if after:
                        replace(source, destination, **kwargs)
                    raise OSError("synthetic replace interruption")
                return replace(source, destination, **kwargs)
            with mock.patch.object(runtime.os, "replace", side_effect=fail):
                with self.assertRaises(OSError):
                    self.apply(token)
            state = runtime.transaction_status(self.txn)
            self.assertEqual(state["current"], "new" if after else "old")
            self.assertEqual(state["journal_state"], "prepared")
            if after:
                self.rollback(token)
                self.assertEqual(self.target.read_bytes(), self.old)

    def test_actual_process_crash_before_or_after_replace_keeps_durable_recovery(self):
        for after in [False, True]:
            with self.subTest(after=after), tempfile.TemporaryDirectory() as temp:
                base = Path(temp).resolve()
                target, candidate, txn = base / self.target.name, base / "candidate", base / "txn"
                target.write_bytes(self.old)
                candidate.write_bytes(self.new)
                token = self.plan(target=target, candidate=candidate, transaction_dir=txn)
                code = """
import runpy, os
from pathlib import Path
m = runpy.run_path(%r)
original = os.replace
def crash(source, destination, **kwargs):
    if Path(destination).name == Path(%r).name:
        if %r: original(source, destination, **kwargs)
        os._exit(73)
    return original(source, destination, **kwargs)
os.replace = crash
m['apply_transaction'].__globals__['_probe_running_obsidian'] = lambda: []
m['apply_transaction'](Path(%r), %r)
""" % (str(SCRIPT), str(target), after, str(txn), token)
                child = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
                self.assertEqual(child.returncode, 73, child.stderr)
                state = runtime.transaction_status(txn)
                self.assertEqual((state["current"], state["journal_state"]), ("new" if after else "old", "prepared"))
                self.assertTrue(state["lock_exists"])
                # Explicit operator-reviewed maintenance step; production never auto-clears stale locks.
                Path(runtime.load_plan(txn, token)["lock"]).unlink()
                with mock.patch.object(runtime, "_probe_running_obsidian", return_value=[]):
                    runtime.rollback_transaction(txn, token)
                self.assertEqual(target.read_bytes(), self.old)

    def test_recheck_before_replace_rejects_newer_runtime_and_changed_identity(self):
        token = self.plan()
        writer = runtime.write_payload
        def interfere(path, content, metadata, **kwargs):
            result = writer(path, content, metadata, **kwargs)
            if Path(path).parent == self.target.parent:
                (self.root / "obsidian-1.2.4.asar").write_bytes(b"new release")
            return result
        with mock.patch.object(runtime, "write_payload", side_effect=interfere):
            with self.assertRaises(ValueError):
                self.apply(token)
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_verified_journal_failure_recovers_from_durable_replaced_state(self):
        token = self.plan()
        save = runtime.save_journal
        def fail_verified(plan, journal, state, **fields):
            if state == "verified":
                raise OSError("synthetic verified-journal failure")
            return save(plan, journal, state, **fields)
        with mock.patch.object(runtime, "save_journal", side_effect=fail_verified):
            with self.assertRaises(OSError):
                self.apply(token)
        status = runtime.transaction_status(self.txn)
        self.assertEqual((status["current"], status["journal_state"]), ("new", "replaced"))
        self.rollback(token)
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_actual_crash_during_temporary_write_preserves_old_target_and_backup(self):
        token = self.plan()
        code = """
import runpy, os
from pathlib import Path
m = runpy.run_path(%r)
globals_ = m['apply_transaction'].__globals__
original = globals_['write_payload']
def partial(path, content, metadata, **kwargs):
    if Path(path).name.startswith('.omd-runtime-'):
        fd = os.open(Path(path).name, os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                     0o600, dir_fd=kwargs['directory_fd'])
        os.write(fd, content[:3])
        os.fsync(fd)
        os._exit(74)
    return original(path, content, metadata, **kwargs)
globals_['write_payload'] = partial
globals_['_probe_running_obsidian'] = lambda: []
m['apply_transaction'](Path(%r), %r)
""" % (str(SCRIPT), str(self.txn), token)
        child = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
        self.assertEqual(child.returncode, 74, child.stderr)
        status = runtime.transaction_status(self.txn)
        self.assertEqual((status["current"], status["journal_state"]), ("old", "prepared"))
        self.assertTrue(status["backup_valid"] and status["lock_exists"] and status["temporary_exists"])
        Path(runtime.load_plan(self.txn, token)["lock"]).unlink()
        self.rollback(token)
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_temporary_source_swap_during_second_process_check_cannot_overwrite_target(self):
        for symlink in [False, True]:
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as temp:
                base = Path(temp).resolve()
                target, candidate, txn = base / self.target.name, base / "candidate", base / "txn"
                target.write_bytes(self.old)
                candidate.write_bytes(self.new)
                token = self.plan(target=target, candidate=candidate, transaction_dir=txn)
                calls = 0
                def interfere():
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        temporary = Path(json.loads((txn / "journal.json").read_text())["temporary"])
                        temporary.unlink()
                        if symlink:
                            temporary.symlink_to(candidate)
                        else:
                            temporary.write_bytes(b"unapproved source bytes")
                    return []
                with mock.patch.object(runtime, "_probe_running_obsidian", side_effect=interfere):
                    with self.assertRaises(ValueError):
                        runtime.apply_transaction(txn, token)
                self.assertEqual(target.read_bytes(), self.old)

    def test_cli_is_standalone_and_has_no_process_bypass(self):
        output = subprocess.run([sys.executable, "-I", "-S", str(SCRIPT), "--help"], capture_output=True, text=True)
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertNotIn("ignore-running", output.stdout)
        planned = subprocess.run([sys.executable, "-I", "-S", str(SCRIPT), "plan", "--target", str(self.target),
                                  "--candidate", str(self.candidate), "--old-sha256", digest(self.old),
                                  "--new-sha256", digest(self.new), "--version", "1.2.3",
                                  "--transaction-dir", str(self.txn)], capture_output=True, text=True)
        self.assertEqual(planned.returncode, 0, planned.stderr)
        self.assertEqual(len(json.loads(planned.stdout)["plan_digest"]), 64)


if __name__ == "__main__":
    unittest.main()
