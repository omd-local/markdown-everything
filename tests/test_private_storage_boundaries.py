"""Unsupported storage must be rejected before private bytes are written."""
import errno
import os
from pathlib import Path
import sqlite3
import stat
from types import SimpleNamespace

import pytest


def _reject_private_file(*_args, **_kwargs):
    raise PermissionError("Private storage is unsupported")


def _cookie_export(path):
    payload = "# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tsession\tprivate-cookie-value\n"
    path.write_text(payload)
    return payload.encode()


def test_cookie_private_failure_preserves_source_and_removes_only_empty_new_target(tmp_path, monkeypatch):
    from omd import _cookies

    source, target = tmp_path / "source.txt", tmp_path / "private.txt"
    original = _cookie_export(source)
    monkeypatch.setattr(_cookies, "require_private_file", _reject_private_file, raising=False)
    with pytest.raises(PermissionError, match="Private storage"):
        _cookies.write_scoped_cookie_jar(source, _cookies.DOUYIN_COOKIE_DOMAINS, target, platform="Douyin")
    assert source.read_bytes() == original
    assert not target.exists()


def test_cookie_private_failure_never_removes_existing_destination(tmp_path, monkeypatch):
    from omd import _cookies

    source, target = tmp_path / "source.txt", tmp_path / "existing.txt"
    _cookie_export(source)
    target.write_bytes(b"existing evidence")
    monkeypatch.setattr(_cookies, "require_private_file", _reject_private_file, raising=False)
    with pytest.raises(FileExistsError):
        _cookies.write_scoped_cookie_jar(source, _cookies.DOUYIN_COOKIE_DOMAINS, target, platform="Douyin")
    assert target.read_bytes() == b"existing evidence"


@pytest.mark.parametrize("entry,folder", [("_stage_cookies", "COOKIES_STAGING"), ("_stage_batch_list", "BATCH_STAGING")])
def test_ui_private_upload_rejects_before_copying(tmp_path, monkeypatch, entry, folder):
    from omd import ui

    source = tmp_path / "source.txt"
    source.write_bytes(b"private input")
    staging = tmp_path / "staging"
    monkeypatch.setattr(ui, folder, staging)
    monkeypatch.setattr(ui, "require_private_file", _reject_private_file, raising=False)
    with pytest.raises(ValueError, match="Private storage"):
        getattr(ui, entry)(str(source))
    assert source.read_bytes() == b"private input"
    assert not [p for p in staging.iterdir() if not p.name.startswith("._")]


def test_ui_private_pasted_batch_rejects_before_writing(tmp_path, monkeypatch):
    from omd import ui

    monkeypatch.setattr(ui, "BATCH_STAGING", tmp_path)
    monkeypatch.setattr(ui, "require_private_file", _reject_private_file, raising=False)
    with pytest.raises((ValueError, PermissionError), match="Private storage"):
        ui._write_pasted_batch_list(["https://example.com/private-source"])
    assert not [p for p in tmp_path.iterdir() if not p.name.startswith("._")]


def test_ordinary_source_staging_remains_available(tmp_path, monkeypatch):
    from omd import ui

    source = tmp_path / "source.pdf"
    source.write_bytes(b"ordinary source")
    monkeypatch.setattr(ui, "require_private_file", lambda *_a, **_k: pytest.fail("private-only guard used"), raising=False)
    result = ui._stage_uploaded_file(str(source), folder=tmp_path / "staging", label="Source", preserve_name=True)
    assert Path(result).read_bytes() == b"ordinary source"


def test_douyin_private_directory_rejects_before_pruning_or_yielding(tmp_path, monkeypatch):
    from omd import reel

    previous = tmp_path / (reel.DOUYIN_PRIVATE_DIR_PREFIX + "999999-old")
    previous.mkdir()
    (previous / "old.txt").write_bytes(b"old evidence")
    monkeypatch.setattr(reel, "require_private_file", _reject_private_file, raising=False)
    monkeypatch.setattr(reel, "_pid_is_running", lambda _pid: False)
    with pytest.raises(PermissionError):
        with reel._private_douyin_cookie_dir(tmp_path):
            pytest.fail("private directory yielded without verified capability")
    assert (previous / "old.txt").read_bytes() == b"old evidence"


def test_unprivate_cache_parent_falls_back_without_opening_sqlite(tmp_path, monkeypatch):
    from omd import retrieval

    tmp_path.chmod(0o755)
    monkeypatch.setattr(retrieval, "_embedding_cache_path", lambda: tmp_path / "cache.sqlite3")
    monkeypatch.setattr(retrieval.sqlite3, "connect", lambda *_a, **_k: pytest.fail("SQLite opened unprivate parent"))
    with retrieval._embedding_cache_connection() as connection:
        assert connection is None
    assert not (tmp_path / "cache.sqlite3").exists()


def test_unprivate_existing_cache_is_never_chmodded_or_deleted(tmp_path, monkeypatch):
    from omd import retrieval

    target = tmp_path / "cache.sqlite3"
    target.write_bytes(b"existing database evidence")
    target.chmod(0o644)
    before = target.stat()
    monkeypatch.setattr(retrieval, "_embedding_cache_path", lambda: target)
    monkeypatch.setattr(retrieval.sqlite3, "connect", lambda *_a, **_k: pytest.fail("SQLite opened unprivate cache"))
    with retrieval._embedding_cache_connection() as connection:
        assert connection is None
    assert target.read_bytes() == b"existing database evidence"
    assert stat.S_IMODE(target.stat().st_mode) == stat.S_IMODE(before.st_mode)


def test_cache_dbmoved_failure_never_reconnects(tmp_path, monkeypatch):
    from omd import retrieval

    target = tmp_path / "cache.sqlite3"
    monkeypatch.setattr(retrieval, "_embedding_cache_path", lambda: target)
    original_stat = os.stat

    def private_parent(path, *args, **kwargs):
        if os.fspath(path) == str(tmp_path):
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid())
        return original_stat(path, *args, **kwargs)

    calls = []
    failure = sqlite3.OperationalError("attempt to write a readonly database")
    failure.sqlite_errorcode = 1032
    failure.sqlite_errorname = "SQLITE_READONLY_DBMOVED"
    connection = SimpleNamespace(
        execute=lambda *_a, **_k: (_ for _ in ()).throw(failure),
        close=lambda: calls.append("close"),
    )
    monkeypatch.setattr(retrieval.os, "stat", private_parent)
    monkeypatch.setattr(retrieval, "require_private_file", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(retrieval.sqlite3, "connect", lambda *_a, **_k: calls.append("connect") or connection)
    with retrieval._embedding_cache_connection() as active:
        assert active is None
    assert calls == ["connect", "close"]


def test_sync_unsupported_publication_is_explicit_and_cleans_temp(tmp_path, monkeypatch):
    from omd import sync_transport

    monkeypatch.setattr(sync_transport.os, "link", lambda *_a, **_k: (_ for _ in ()).throw(OSError(errno.ENOTSUP, "unsupported")))
    with pytest.raises(OSError, match="atomic.*publication"):
        sync_transport._write_new_file(tmp_path, "job.json", "complete payload")
    assert not [p for p in tmp_path.iterdir() if not p.name.startswith("._")]


def test_sync_duplicate_publication_still_preserves_existing_file(tmp_path, monkeypatch):
    from omd import sync_transport

    target = tmp_path / "job.json"
    target.write_bytes(b"existing evidence")
    monkeypatch.setattr(sync_transport.os, "link", lambda *_a, **_k: (_ for _ in ()).throw(FileExistsError(errno.EEXIST, "exists")))
    assert not sync_transport._write_new_file(tmp_path, "job.json", "replacement")
    assert target.read_bytes() == b"existing evidence"
    assert sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith("._")) == ["job.json"]


@pytest.mark.parametrize("replacement", ["nonempty", "replaced", "symlink"])
def test_empty_created_cleanup_preserves_nonempty_or_replaced_targets(tmp_path, replacement):
    from omd._io import remove_created_empty_file

    target = tmp_path / "target"
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    try:
        original = os.fstat(descriptor)
        if replacement == "nonempty":
            os.write(descriptor, b"keep evidence")
        else:
            target.unlink()
            if replacement == "replaced":
                target.write_bytes(b"keep replacement")
            else:
                source = tmp_path / "source"
                source.write_bytes(b"keep source")
                target.symlink_to(source)
        before = target.read_bytes()
        remove_created_empty_file(target, original)
        assert target.read_bytes() == before
        assert target.is_symlink() == (replacement == "symlink")
    finally:
        os.close(descriptor)


def test_existing_private_descriptor_validation_never_chmods(tmp_path, monkeypatch):
    from omd import _io

    descriptor = os.open(tmp_path / "existing", os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
    try:
        monkeypatch.setattr(_io.os, "fchmod", lambda *_a: pytest.fail("existing file chmodded"))
        with pytest.raises(PermissionError):
            _io.require_private_file(descriptor, set_permissions=False)
    finally:
        os.close(descriptor)


def test_native_cookie_rejection_writes_no_secret_bytes(tmp_path, filesystem_capabilities):
    from omd import _cookies

    if filesystem_capabilities["private_files"]:
        pytest.skip("Native unsupported-storage branch; private storage is supported here")
    source, target = tmp_path / "source.txt", tmp_path / "private.txt"
    before = _cookie_export(source)
    with pytest.raises(PermissionError):
        _cookies.write_scoped_cookie_jar(source, _cookies.DOUYIN_COOKIE_DOMAINS, target, platform="Douyin")
    assert source.read_bytes() == before
    assert not target.exists()


def test_native_cache_refusal_preserves_memory_embeddings(tmp_path, monkeypatch, filesystem_capabilities):
    from omd import retrieval

    if filesystem_capabilities["private_files"]:
        pytest.skip("Native unsupported-storage branch; private storage is supported here")
    monkeypatch.setattr(retrieval, "_embedding_cache_path", lambda: tmp_path / "cache.sqlite3")
    monkeypatch.setattr(retrieval.sqlite3, "connect", lambda *_a, **_k: pytest.fail("unprivate SQLite opened"))
    calls = []
    monkeypatch.setattr(retrieval, "request_ollama_json", lambda *_a, **_k: calls.append("embed") or {"embeddings": [[1.0, 0.0]]})
    retrieval._EMBEDDING_CACHE.clear()
    config = retrieval.SemanticRecallConfig(model="bge-m3", host="http://localhost:11434", model_revision="same-build")
    first = retrieval._semantic_text_embeddings(config, ["alpha"])
    assert retrieval._semantic_text_embeddings(config, ["alpha"]) == first == [(1.0, 0.0)]
    assert calls == ["embed"]
    assert not (tmp_path / "cache.sqlite3").exists()
    retrieval._EMBEDDING_CACHE.clear()


def test_native_sync_refusal_retains_no_partial_publication(tmp_path, filesystem_capabilities):
    from omd import sync_transport

    if filesystem_capabilities["hardlinks"]:
        pytest.skip("Native unsupported-storage branch; hardlink publication is supported here")
    with pytest.raises(OSError, match="atomic.*publication"):
        sync_transport._write_new_file(tmp_path, "job.json", "complete payload")
    assert not [p for p in tmp_path.iterdir() if not p.name.startswith("._")]


def test_cache_symlink_is_rejected_without_mutating_source(tmp_path, monkeypatch):
    from omd import retrieval

    source = tmp_path / "source.sqlite3"
    source.write_bytes(b"existing database evidence")
    target = tmp_path / "cache.sqlite3"
    target.symlink_to(source)
    monkeypatch.setattr(retrieval, "_embedding_cache_path", lambda: target)
    monkeypatch.setattr(retrieval.sqlite3, "connect", lambda *_a, **_k: pytest.fail("symlink SQLite opened"))
    with retrieval._embedding_cache_connection() as connection:
        assert connection is None
    assert source.read_bytes() == b"existing database evidence"
    assert target.is_symlink()


@pytest.mark.parametrize("entry,folder", [("_stage_cookies", "COOKIES_STAGING"), ("_stage_batch_list", "BATCH_STAGING"), ("_write_pasted_batch_list", "BATCH_STAGING")])
def test_native_ui_refusal_does_not_stage_private_bytes(tmp_path, monkeypatch, filesystem_capabilities, entry, folder):
    from omd import ui

    if filesystem_capabilities["private_files"]:
        pytest.skip("Native unsupported-storage branch; private storage is supported here")
    source = tmp_path / "source.txt"
    source.write_bytes(b"private input")
    staging = tmp_path / "staging"
    monkeypatch.setattr(ui, folder, staging)
    argument = ["https://example.com/private-source"] if entry == "_write_pasted_batch_list" else str(source)
    with pytest.raises((ValueError, PermissionError), match="Private storage"):
        getattr(ui, entry)(argument)
    assert source.read_bytes() == b"private input"
    assert not [p for p in staging.iterdir() if not p.name.startswith("._")]


def test_native_douyin_refusal_preserves_previous_cookie_directories(tmp_path, monkeypatch, filesystem_capabilities):
    from omd import reel

    if filesystem_capabilities["private_files"]:
        pytest.skip("Native unsupported-storage branch; private storage is supported here")
    previous = tmp_path / (reel.DOUYIN_PRIVATE_DIR_PREFIX + "999999-old")
    previous.mkdir()
    (previous / "old.txt").write_bytes(b"previous evidence")
    monkeypatch.setattr(reel, "_pid_is_running", lambda _pid: False)
    with pytest.raises(PermissionError):
        with reel._private_douyin_cookie_dir(tmp_path):
            pytest.fail("unsupported private directory yielded")
    reel._prune_stale_douyin_cookie_dirs(tmp_path)
    assert (previous / "old.txt").read_bytes() == b"previous evidence"
    assert [p for p in tmp_path.iterdir() if not p.name.startswith("._")] == [previous]


def test_private_descriptor_rejects_a_different_owner(tmp_path, monkeypatch):
    from omd import _io

    descriptor = os.open(tmp_path / "new", os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    try:
        original_fstat = os.fstat
        monkeypatch.setattr(_io.os, "fchmod", lambda *_a: None)
        monkeypatch.setattr(
            _io.os, "fstat",
            lambda fd: SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=os.geteuid() + 1)
            if fd == descriptor else original_fstat(fd),
        )
        with pytest.raises(PermissionError):
            _io.require_private_file(descriptor)
    finally:
        os.close(descriptor)
