#!/usr/bin/env python3
"""Explicit local byte delivery with durable backup and conservative recovery.

Standalone standard-library tool: run with python -I -S. It neither downloads
nor constructs a runtime payload, and never starts or modifies an updater.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time


SCHEMA = 1
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
HASH = re.compile(r"[0-9a-f]{64}")
STATES = {"planned", "prepared", "replaced", "verified", "rolled_back"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sha(content):
    return hashlib.sha256(content).hexdigest()


def absolute(value):
    path = Path(value)
    require(path.is_absolute() and ".." not in path.parts, "paths must be absolute without '..'")
    return path


def directories(path):
    """Reject links in every existing parent; retain directory identities."""
    result = []
    for parent in reversed(absolute(path).parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode), "a parent is a symlink or not a directory")
        result.append({"path": str(parent), "dev": info.st_dev, "ino": info.st_ino,
                       "uid": info.st_uid, "mode": stat.S_IMODE(info.st_mode)})
    return result


def metadata(info):
    return {"dev": info.st_dev, "ino": info.st_ino, "size": info.st_size,
            "uid": info.st_uid, "gid": info.st_gid, "mode": stat.S_IMODE(info.st_mode),
            "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns,
            "atime_ns": info.st_atime_ns, "nlink": info.st_nlink,
            "flags": getattr(info, "st_flags", 0), "birthtime": getattr(info, "st_birthtime", None)}


def identity(value):
    return {key: item for key, item in value.items() if key != "atime_ns"}


def regular(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "file must be regular and not hard-linked")
    require(info.st_uid == os.geteuid(), "file must be owned by the effective user")


def read_file(path):
    path = absolute(path)
    directories(path)
    return _read_regular(path)


def _read_regular(path, directory_fd=None):
    before = os.stat(path, dir_fd=directory_fd, follow_symlinks=False)
    regular(before)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd)
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        require(identity(metadata(before)) == identity(metadata(opened)), "file identity changed while opening")
        content = handle.read()
        require(identity(metadata(opened)) == identity(metadata(os.fstat(handle.fileno()))), "file changed while reading")
    after = os.stat(path, dir_fd=directory_fd, follow_symlinks=False)
    require(identity(metadata(before)) == identity(metadata(after)), "file changed after reading")
    return content, metadata(opened)


def fsync_directory(path):
    directories(Path(path) / "entry")
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def remove_created(path, created, directory_fd=None):
    name = path.name if directory_fd is not None else path
    try:
        current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISREG(current.st_mode) and (current.st_dev, current.st_ino) == (created["dev"], created["ino"]):
        os.unlink(name, dir_fd=directory_fd)
        if directory_fd is None:
            fsync_directory(path.parent)
        else:
            os.fsync(directory_fd)


def write_payload(path, content, original, *, directory_fd=None, metadata_source=None):
    """Exclusive independent file, with verified original ownership/mode/mtime."""
    path = absolute(path)
    directories(path)
    name = path.name if directory_fd is not None else path
    descriptor = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory_fd)
    created = metadata(os.fstat(descriptor))
    try:
        with os.fdopen(descriptor, "r+b") as handle:
            if metadata_source is not None:
                _clone_metadata(metadata_source, handle.fileno())
            handle.seek(0)
            handle.truncate(0)
            handle.write(content)
            handle.flush()
            current = os.fstat(handle.fileno())
            if (current.st_uid, current.st_gid) != (original["uid"], original["gid"]):
                os.fchown(handle.fileno(), original["uid"], original["gid"])
            os.fchmod(handle.fileno(), original["mode"])
            os.utime(handle.fileno(), ns=(original["atime_ns"], original["mtime_ns"]))
            os.fsync(handle.fileno())
        actual, info = _read_regular(name, directory_fd)
        require(actual == content, "written contents failed verification")
        preserved(info, original)
        if metadata_source is not None:
            require(security_snapshot(path, directory_fd) == metadata_source["security"],
                    "copied security metadata changed after writing")
        if directory_fd is None:
            fsync_directory(path.parent)
        else:
            os.fsync(directory_fd)
        return info
    except BaseException:
        remove_created(path, created, directory_fd)
        raise


def private_metadata():
    now = time.time_ns()
    return {"uid": os.geteuid(), "gid": os.getegid(), "mode": 0o600,
            "atime_ns": now, "mtime_ns": now, "flags": 0}


def preserved(actual, original):
    require(all(actual[key] == original[key] for key in ("uid", "gid", "mode", "mtime_ns", "flags")),
            "ownership, mode, mtime or flags changed")


def _inspection(arguments):
    try:
        result = subprocess.run(arguments, capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("security metadata inspection unavailable") from exc
    require(result.returncode == 0 and not result.stderr.strip(), "security metadata inspection failed")
    return result.stdout


def security_snapshot(path, directory_fd=None):
    """Read-only fingerprints; never set/delete xattrs, ACLs or file flags."""
    path = absolute(path)
    directories(path)
    name = path.name if directory_fd is not None else path
    before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    regular(before)
    require(getattr(before, "st_flags", 0) == 0, "nonzero file flags require separate maintenance")
    require(identity(metadata(path.lstat())) == identity(metadata(before)), "metadata path identity changed")
    values, acl = {}, []
    if sys.platform == "darwin":
        names = _inspection(["/usr/bin/xattr", str(path)]).splitlines()
        require(len(set(names)) == len(names), "ambiguous attribute listing")
        for attribute in sorted(names):
            require(not attribute.startswith("-") and re.fullmatch(r"[A-Za-z0-9_.:-]+", attribute),
                    "unsupported attribute name")
            value = bytes.fromhex(_inspection(["/usr/bin/xattr", "-px", attribute, str(path)]))
            values[attribute] = {"sha256": sha(value), "size": len(value)}
        rows = _inspection(["/bin/ls", "-ldne", str(path)]).splitlines()
        require(rows and rows[0].startswith("-"), "unrecognized ACL listing")
        for row in rows[1:]:
            require(re.fullmatch(r"\s*[0-9]+: .+", row), "unrecognized ACL entry")
            acl.append(row.strip())
    elif sys.platform == "linux":
        require(hasattr(os, "listxattr") and hasattr(os, "getxattr"), "attribute inspection unavailable")
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd)
        try:
            require(identity(metadata(os.fstat(descriptor))) == identity(metadata(before)), "attribute file identity changed")
            for attribute in sorted(os.listxattr(descriptor)):
                value = os.getxattr(descriptor, attribute)
                values[attribute] = {"sha256": sha(value), "size": len(value)}
        finally:
            os.close(descriptor)
        require(not values, "Linux metadata preservation supports attribute-free files only")
    else:
        raise ValueError("unsupported metadata platform")
    after = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    require(identity(metadata(before)) == identity(metadata(after))
            == identity(metadata(path.lstat())), "security metadata changed during inspection")
    return {"xattrs": values, "acl": acl, "flags": 0}


def _native_copy(source_fd, destination_fd):
    if sys.platform == "linux":
        return  # security_snapshot has required an attribute-free source.
    require(sys.platform == "darwin", "native metadata copy unavailable")
    import ctypes

    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    copy = library.fcopyfile
    copy.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    copy.restype = ctypes.c_int
    if copy(source_fd, destination_fd, None, 15) != 0:  # COPYFILE_ALL: ACL|STAT|XATTR|DATA.
        error = ctypes.get_errno()
        raise OSError(error, "native metadata copy failed")


def _clone_metadata(source, destination_fd):
    path, directory_fd = Path(source["path"]), source.get("directory_fd")
    name = path.name if directory_fd is not None else path
    content, info = _read_regular(name, directory_fd)
    require(identity(info) == identity(source["stat"]) and sha(content) == source["sha256"],
            "metadata source identity/content changed")
    require(security_snapshot(path, directory_fd) == source["security"], "metadata source protection changed")
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd)
    try:
        require(identity(metadata(os.fstat(descriptor))) == identity(info), "metadata source changed while opening")
        _native_copy(descriptor, destination_fd)
        require(identity(metadata(os.fstat(descriptor))) == identity(info), "metadata source changed while copying")
    finally:
        os.close(descriptor)
    require(security_snapshot(path, directory_fd) == source["security"], "metadata source protection changed while copying")


def write_json(path, value, *, exclusive=False):
    if exclusive:
        write_payload(path, canonical(value), private_metadata())
        return
    read_file(path)  # Refuse an unexpected link/nonregular existing journal.
    temporary = path.with_name("." + path.name + "." + secrets.token_hex(12))
    created = write_payload(temporary, canonical(value), private_metadata())
    try:
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        remove_created(temporary, created)


def read_json(path):
    return json.loads(read_file(path)[0])


def version_check(target, version):
    match = VERSION.fullmatch(version)
    require(match is not None, "unknown version; require a numeric major.minor.patch")
    require(target.name == f"obsidian-{version}.asar", "target filename does not match the explicit version")
    expected = tuple(map(int, match.groups()))
    for sibling in target.parent.glob("obsidian-*.asar"):
        parsed = VERSION.fullmatch(sibling.name[len("obsidian-"):-len(".asar")])
        require(parsed is not None, "unknown sibling runtime version exists")
        require(tuple(map(int, parsed.groups())) <= expected, "a newer runtime already exists; plan is obsolete")


def lock_path(target):
    return target.with_name(".omd-local-runtime-" + sha(target.name.encode())[:20] + ".lock")


def create_plan(*, target, candidate, expected_old_sha256, expected_new_sha256, version, transaction_dir):
    target, candidate, txn = map(absolute, (target, candidate, transaction_dir))
    require(target != candidate, "candidate must be independent of target")
    require(HASH.fullmatch(expected_old_sha256) and HASH.fullmatch(expected_new_sha256), "invalid SHA-256")
    require(expected_old_sha256 != expected_new_sha256, "old and new hashes must differ")
    target_parents, candidate_parents = directories(target), directories(candidate)
    directories(txn)
    version_check(target, version)
    old, target_stat = read_file(target)
    new, candidate_stat = read_file(candidate)
    require(sha(old) == expected_old_sha256 and sha(new) == expected_new_sha256, "approved hash mismatch")
    security = security_snapshot(target)
    require(identity(read_file(target)[1]) == identity(target_stat), "target changed while planning metadata")
    txn.mkdir(mode=0o700)
    fsync_directory(txn.parent)
    plan = {"schema": SCHEMA, "target": str(target), "candidate": str(candidate),
            "version": version, "old_sha256": expected_old_sha256, "new_sha256": expected_new_sha256,
            "target_stat": target_stat, "candidate_stat": candidate_stat,
            "security": security,
            "target_parents": target_parents, "candidate_parents": candidate_parents,
            "transaction_dir": str(txn), "transaction_parents": directories(txn / "entry"),
            "backup": str(txn / "backup.bin"), "lock": str(lock_path(target))}
    write_json(txn / "plan.json", plan, exclusive=True)
    token = sha(canonical(plan))
    write_json(txn / "journal.json", {"schema": SCHEMA, "plan_digest": token, "state": "planned"}, exclusive=True)
    return transaction_status(txn)


def load_plan(transaction_dir, plan_digest=None):
    txn = absolute(transaction_dir)
    plan = read_json(txn / "plan.json")
    require(plan["schema"] == SCHEMA, "unknown plan schema")
    require(plan["transaction_dir"] == str(txn) and directories(txn / "entry") == plan["transaction_parents"],
            "transaction directory identity changed")
    require(plan["backup"] == str(txn / "backup.bin"), "invalid backup location")
    target = absolute(plan["target"])
    require(plan["lock"] == str(lock_path(target)), "invalid lock location")
    require(HASH.fullmatch(plan["old_sha256"]) and HASH.fullmatch(plan["new_sha256"]), "invalid planned hashes")
    if plan_digest is not None:
        require(sha(canonical(plan)) == plan_digest, "plan digest mismatch")
    return plan


def journal_for(plan):
    result = read_json(Path(plan["transaction_dir"]) / "journal.json")
    require(result["schema"] == SCHEMA and result["plan_digest"] == sha(canonical(plan)), "journal/plan mismatch")
    require(result["state"] in STATES, "unknown journal state")
    return result


def save_journal(plan, journal, state, **fields):
    journal.update(fields)
    journal["state"] = state
    write_json(Path(plan["transaction_dir"]) / "journal.json", journal)


def target_context(plan):
    target = Path(plan["target"])
    require(directories(target) == plan["target_parents"], "target parent identity changed")
    require(directories(Path(plan["transaction_dir"]) / "entry") == plan["transaction_parents"], "transaction parent identity changed")
    version_check(target, plan["version"])
    return target


@contextmanager
def target_lock(plan):
    target_context(plan)
    path = Path(plan["lock"])
    info = write_payload(path, canonical({"transaction_dir": plan["transaction_dir"],
                                         "plan_digest": sha(canonical(plan)), "pid": os.getpid()}), private_metadata())
    try:
        yield
    finally:
        remove_created(path, info)


def _probe_running_obsidian():
    """Read every process; inability to inspect is a maintenance failure."""
    require(sys.platform in {"darwin", "linux"}, "process inspection is supported only on Darwin/Linux")
    try:
        result = subprocess.run(["/bin/ps", "-axo", "pid=,comm="], capture_output=True, text=True,
                                check=False, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("cannot inspect running processes") from exc
    require(result.returncode == 0 and result.stdout.strip() and not result.stderr.strip(),
            "process inspection failed or returned no processes")
    found = []
    for row in result.stdout.splitlines():
        fields = row.strip().split(maxsplit=1)
        require(len(fields) == 2 and fields[0].isdigit() and fields[1], "unrecognized process listing")
        executable = fields[1].rsplit("/", 1)[-1]
        if re.match(r"^obsidian(?:\s|$|-)", executable, re.IGNORECASE):
            found.append(row.strip())
    return found


def _require_maintenance():
    require(not _probe_running_obsidian(), "Obsidian or a Helper is running; exclusive maintenance required")


def backup_for(plan, journal):
    content, info = read_file(Path(plan["backup"]))
    require(sha(content) == plan["old_sha256"], "backup checksum mismatch")
    preserved(info, plan["target_stat"])
    require(security_snapshot(Path(plan["backup"])) == plan["security"], "backup security metadata changed")
    require((info["dev"], info["ino"]) != (plan["target_stat"]["dev"], plan["target_stat"]["ino"]), "backup is not independent")
    if "backup_stat" in journal:
        require(identity(info) == identity(journal["backup_stat"]), "backup identity/stat changed")
    return content, info


def publish(plan, journal, content, expected_content, expected_stat):
    target = target_context(plan)
    directory_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parent = os.fstat(directory_fd)
        frozen = plan["target_parents"][-1]
        require((parent.st_dev, parent.st_ino, parent.st_uid, stat.S_IMODE(parent.st_mode))
                == (frozen["dev"], frozen["ino"], frozen["uid"], frozen["mode"]), "target directory identity changed")
        temporary = target.with_name(".omd-runtime-" + secrets.token_hex(12) + ".tmp")
        save_journal(plan, journal, "prepared", temporary=str(temporary))
        source = {"path": str(target), "directory_fd": directory_fd, "stat": expected_stat,
                  "sha256": sha(expected_content), "security": plan["security"]}
        created = write_payload(temporary, content, plan["target_stat"], directory_fd=directory_fd,
                                metadata_source=source)
        try:
            _require_maintenance()
            target_context(plan)
            require(security_snapshot(target, directory_fd) == plan["security"], "target protection changed before replace")
            require(security_snapshot(temporary, directory_fd) == plan["security"], "temporary protection changed before replace")
            current, info = _read_regular(target.name, directory_fd)
            require(current == expected_content and identity(info) == identity(expected_stat), "target changed before replace")
            source, info = _read_regular(temporary.name, directory_fd)
            require(source == content and identity(info) == identity(created), "temporary source changed before replace")
            os.replace(temporary.name, target.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            os.fsync(directory_fd)
            save_journal(plan, journal, "replaced")
            actual, info = _read_regular(target.name, directory_fd)
            require(actual == content, "replacement verification failed")
            require((info["dev"], info["ino"]) == (created["dev"], created["ino"]), "replacement identity changed")
            preserved(info, plan["target_stat"])
            require(security_snapshot(target, directory_fd) == plan["security"], "replacement protection verification failed")
        finally:
            remove_created(temporary, created, directory_fd)
    finally:
        os.close(directory_fd)


def apply_transaction(transaction_dir, plan_digest):
    require(isinstance(plan_digest, str) and HASH.fullmatch(plan_digest), "explicit 64-hex plan digest required")
    plan = load_plan(transaction_dir, plan_digest)
    _require_maintenance()
    with target_lock(plan):
        journal = journal_for(plan)
        target = target_context(plan)
        current, info = read_file(target)
        current_hash = sha(current)
        require(security_snapshot(target) == plan["security"], "target security metadata changed")
        require(journal["state"] != "rolled_back", "retired transaction; create a new plan")
        if current_hash == plan["new_sha256"]:
            require(journal["state"] in {"prepared", "replaced", "verified"}, "unexplained new payload")
            backup_for(plan, journal)
            preserved(info, plan["target_stat"])
        else:
            require(current_hash == plan["old_sha256"], "unknown current payload; refusing overwrite")
            require(identity(info) == identity(plan["target_stat"]), "planned target identity/stat changed")
            require(journal["state"] in {"planned", "prepared"}, "unexpected old payload in completed transaction")
            candidate = Path(plan["candidate"])
            require(directories(candidate) == plan["candidate_parents"], "candidate parent identity changed")
            content, candidate_stat = read_file(candidate)
            require(sha(content) == plan["new_sha256"] and identity(candidate_stat) == identity(plan["candidate_stat"]), "candidate identity/hash changed")
            if journal["state"] == "planned":
                source = {"path": str(target), "stat": info, "sha256": current_hash, "security": plan["security"]}
                backup_stat = write_payload(Path(plan["backup"]), current, plan["target_stat"], metadata_source=source)
                save_journal(plan, journal, "prepared", backup_stat=backup_stat)
            backup_for(plan, journal)
            if journal.get("temporary"):
                require(not os.path.lexists(journal["temporary"]), "interrupted temporary file exists; explicit maintenance review required")
            publish(plan, journal, content, current, info)
        save_journal(plan, journal, "verified")
    return transaction_status(transaction_dir)


def rollback_transaction(transaction_dir, plan_digest):
    require(isinstance(plan_digest, str) and HASH.fullmatch(plan_digest), "explicit 64-hex plan digest required")
    plan = load_plan(transaction_dir, plan_digest)
    _require_maintenance()
    with target_lock(plan):
        journal = journal_for(plan)
        target = target_context(plan)
        current, info = read_file(target)
        require(sha(current) in {plan["old_sha256"], plan["new_sha256"]}, "unknown current payload; refusing rollback")
        preserved(info, plan["target_stat"])
        require(security_snapshot(target) == plan["security"], "target security metadata changed")
        backup = None
        if os.path.lexists(plan["backup"]):
            backup, _ = backup_for(plan, journal)
        if sha(current) == plan["new_sha256"]:
            require(backup is not None, "backup missing; refusing rollback")
            publish(plan, journal, backup, current, info)
        save_journal(plan, journal, "rolled_back")
    return transaction_status(transaction_dir)


def transaction_status(transaction_dir):
    plan = load_plan(transaction_dir)
    journal = journal_for(plan)
    result = {"plan_digest": sha(canonical(plan)), "journal_state": journal["state"],
              "target": plan["target"], "version": plan["version"], "backup": plan["backup"],
              "lock": plan["lock"], "lock_exists": os.path.lexists(plan["lock"]),
              "temporary": journal.get("temporary"),
              "temporary_exists": bool(journal.get("temporary") and os.path.lexists(journal["temporary"])),
              "backup_valid": False, "security_valid": False}
    try:
        target_context(plan)
    except (OSError, ValueError) as exc:
        result["operation_blocker"] = str(exc)
    try:
        content, _ = read_file(Path(plan["target"]))
        actual = sha(content)
        result["current_sha256"] = actual
        result["current"] = ("old" if actual == plan["old_sha256"] else
                             "new" if actual == plan["new_sha256"] else "unknown")
    except (OSError, ValueError) as exc:
        result.update(current="blocked", target_error=str(exc))
    try:
        require(security_snapshot(Path(plan["target"])) == plan["security"], "target security metadata changed")
        result["security_valid"] = True
    except (OSError, ValueError) as exc:
        result["security_error"] = str(exc)
    try:
        backup_for(plan, journal)
        result["backup_valid"] = True
    except (OSError, ValueError) as exc:
        result["backup_error"] = str(exc)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="freeze exact local paths, identities, version and hashes")
    for flag in ("target", "candidate", "old-sha256", "new-sha256", "version", "transaction-dir"):
        plan.add_argument("--" + flag, required=True)
    for name in ("apply", "rollback", "status"):
        command = commands.add_parser(name)
        command.add_argument("--transaction-dir", required=True)
        if name != "status":
            command.add_argument("--plan-digest", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            result = create_plan(target=args.target, candidate=args.candidate,
                                 expected_old_sha256=args.old_sha256, expected_new_sha256=args.new_sha256,
                                 version=args.version, transaction_dir=args.transaction_dir)
        elif args.command == "status":
            result = transaction_status(args.transaction_dir)
        else:
            operation = apply_transaction if args.command == "apply" else rollback_transaction
            result = operation(args.transaction_dir, args.plan_digest)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
