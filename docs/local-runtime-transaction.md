# Explicit local runtime transaction

`scripts/local_runtime_transaction.py` is a standalone standard-library maintenance tool. Run it with `python3 -I -S`; it does not import OMD or require installed dependencies. It verifies and locally replaces a byte payload supplied by the operator. It contains no vendor archive, generated patch, candidate, fixed release/hash, updater integration or network operation. It does not alter signing, application security settings or background services.

Use it only when a separately reviewed local payload and both approved SHA-256 values are available. The tool does not generate, authenticate or decide whether to trust that payload. Passing the hash of an arbitrary candidate is not a review. The explicit numeric version must match the exact target filename `obsidian-<major.minor.patch>.asar`. This binds the declared version and approved hashes to one local file; it does not infer an embedded version from an opaque archive. Unknown version forms, unknown version-shaped sibling archives and any newer sibling runtime are rejected. A later application update invalidates the old plan; this tool never follows or patches a new release automatically.

## Prepare and review a plan

All paths must be absolute, with existing ordinary parent directories and no `..` or symbolic links. Target/candidate files must be regular, independently stored, single-linked and owned by the current effective user. Run as the ordinary runtime-file owner, without elevating privileges. Supply a new, nonexistent transaction directory whose parent already exists. Keep the transaction directory and its backup until rollback is no longer needed.

Set the following shell variables to explicitly reviewed local values: `RUNTIME`, `CANDIDATE`, `VERSION`, `OLD_SHA256`, `NEW_SHA256`, and `TRANSACTION_DIR`. No real paths or candidate hashes are prescribed here.

```sh
python3 -I -S scripts/local_runtime_transaction.py plan \
  --target "$RUNTIME" --candidate "$CANDIDATE" --version "$VERSION" \
  --old-sha256 "$OLD_SHA256" --new-sha256 "$NEW_SHA256" \
  --transaction-dir "$TRANSACTION_DIR"
```

Plan does not replace the target and does not require stopping the application. It creates an exclusive private transaction directory, `plan.json` and `journal.json`, and reports a `plan_digest`. Review `plan.json`: it freezes the exact target/candidate/backup/lock paths, version, approved hashes, target/candidate file identities, ancestor-directory identities and the target's security metadata. File identity includes device/inode, size, owner/group, mode, link count, mtime, ctime, flags and available birthtime. Directory identity excludes timestamps because creating a lock or temporary file legitimately changes those. Approval is the exact canonical plan digest, not a checkbox; changing the plan causes application or rollback to fail.

## Apply during exclusive maintenance

Quit Obsidian normally and ensure every Obsidian/Helper process has exited. Keep the application closed, prevent another operator/tool from replacing these files, and do not launch an update throughout maintenance. The production tool reads all processes using `ps` on Darwin/Linux before the operation and again immediately before replacement. Any matching Obsidian/Helper process, unknown platform, failed/unparseable process listing or inability to inspect processes blocks the operation. There is no production process-override API argument or CLI flag.

```sh
python3 -I -S scripts/local_runtime_transaction.py apply \
  --transaction-dir "$TRANSACTION_DIR" --plan-digest "$PLAN_DIGEST"
```

The target directory must be writable. The tool takes an exclusive target-sibling lock shared by all its transactions for that target. It writes an exclusive independent backup, verifies contents and preserved owner/group/mode/mtime/security metadata, flushes the file and directory, and durably records `prepared`. It opens and verifies a target-directory descriptor, writes the candidate to an exclusive temporary file anchored to that descriptor, and preserves those same required metadata fields. Before replacing, it rechecks processes, target/transaction parent identities, sibling versions and security metadata, then rechecks the exact current target and temporary source contents/identities. It uses descriptor-anchored `os.replace`, flushes the target directory, records `replaced`, verifies the final content/identity/required metadata and records `verified`.

On Darwin, the tool uses the system `fcopyfile(COPYFILE_ALL)` API through standard-library `ctypes` to copy the verified source into an already exclusively opened backup/temporary file. It overwrites payload bytes on that same descriptor, restores owner/group/mode/mtime, then verifies the result. Read-only `/usr/bin/xattr` queries freeze every supported attribute name/value fingerprint, including protected attributes when present; read-only `/bin/ls -ldne` freezes numbered ACL entries. Source, backup, temporary and final metadata must match the plan. No xattr/ACL/flag setters or removal commands are used, and unsupported attribute names or failed/unparseable inspection stop delivery. Nonzero source file flags are rejected instead of being cleared. On Linux, standard-library xattr inspection is required and only attribute-free targets are supported; nonempty attributes/ACL metadata are conservatively rejected.

These are selective preservation guarantees, not an exact copy of every timestamp. Atomic replacement creates a new inode and changes ctime; Darwin native copying can produce a different birthtime. Birthtime is recorded for checking an existing file's identity but equality across replacement is not promised. Reads can also update atime. The tool does not try to reset these fields through additional platform setters. Preserved contents, owner/group/mode/mtime, accepted flags, attribute fingerprints and ACL entries remain explicit verification gates.

The backup is never overwritten. A prepared transaction can resume only with its verified backup and unchanged planned original; an interrupted temporary file requires explicit maintenance review first. Repeating apply against this transaction's already verified new bytes is idempotent. A rolled-back transaction is retired; create a new plan to apply again.

## Inspect and recover

```sh
python3 -I -S scripts/local_runtime_transaction.py status \
  --transaction-dir "$TRANSACTION_DIR"
python3 -I -S scripts/local_runtime_transaction.py rollback \
  --transaction-dir "$TRANSACTION_DIR" --plan-digest "$PLAN_DIGEST"
```

Status is read-only and requires neither application shutdown nor a supplied approval digest. It reports the current safely read hash as `old`, `new`, `unknown` or `blocked`, the journal state, backup/security validity, lock presence and known temporary path/presence. A newer runtime/changed directory is reported as an operation blocker independently of a safely readable actual hash. Journal state is not assumed to prove what bytes survived an interruption.

Rollback requires the same exclusive maintenance/process checks and target lock as apply. It can restore the verified backup only when the current hash is exactly this transaction's new hash; current old bytes are an idempotent no-op followed by a `rolled_back` journal. A verified backup must retain its recorded identity, contents and metadata. Unknown current bytes, new/unknown runtime versions, corrupt/replaced/linked backups, changed parents or unsafe files are never overwritten. Recovery can start from `prepared` even if an interruption occurred after replacement and before the journal advanced. A request to roll back an unapplied plan can safely retire it while the original is intact.

Ordinary exceptions remove only temporary/lock inodes created by that invocation. A hard process exit can leave a stale lock and/or temporary file. The tool never automatically clears, steals or times out a lock, even for the same transaction. Status exposes that condition. Under exclusive maintenance, inspect the transaction, actual hash, lock owner/process and known temporary path; establish that no other transaction process is alive before explicitly removing an owned stale lock. Preserve the plan/journal/backup as recovery evidence. A partial or corrupt backup requires separate review, not an overwrite or an automatic retry. File and directory `fsync` failures stop the operation; they are not ignored.

## Limits and tests

Exclusive maintenance is a requirement, not a claim that `ps` prevents a process from starting later. This tool is not an atomic compare-and-swap against malicious concurrent filesystem changes. Public process snapshots and repeated identity/hash checks address cooperative maintenance; no daemon, updater hook, vendor patch or security bypass is introduced. Durability depends on the local filesystem honoring exclusive creation, atomic same-directory replacement and `fsync`. A crash before a directory flush may leave either approved payload, which status must inspect. Keep the approved candidate available for apply; rollback depends on the transaction backup rather than the candidate.

The offline test suite uses synthetic bytes and temporary directories only. It tests hashes/versions, newer runtimes, symbolic links, ownership/nonregular/hard-linked files, same-target locks, damaged/replaced backups, failed/busy process checks, repeated apply/rollback, write/fsync errors and real child-process exits before/after target replacement. Tests replace only the private process-inspection function while operating on those synthetic files; the production API has no bypass parameter. Run with the repository's existing test environment:

```sh
python -m pytest -q tests/test_local_runtime_transaction.py
```

This standalone script and document are included in the source distribution. No new wheel entry point or OMD CLI command is added.
