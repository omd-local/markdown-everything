"""Fail-closed source-building boundaries; actual upstream builds run separately."""

from __future__ import annotations

import copy
import difflib
import hashlib
import importlib.util
import io
import json
import os
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/pillow-backport/build_backport.py"
SPEC = importlib.util.spec_from_file_location("pillow_backport_builder", SCRIPT)
assert SPEC and SPEC.loader
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tar_fixture(path: Path, entries: list[tuple[str, bytes | str, bytes]]) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for name, data, kind in entries:
            info = tarfile.TarInfo(name)
            info.type = kind
            if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                info.linkname = str(data)
                archive.addfile(info)
            elif kind == tarfile.REGTYPE:
                assert isinstance(data, bytes)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            else:
                archive.addfile(info)
    return path


@pytest.fixture
def source_inputs(tmp_path):
    files = {
        "LICENSE": b"Pillow MIT-CMU copyright notice\n",
        "src/_imagingmath.c": b"/* original implementation */\n",
        "Tests/test_imagemath_lambda_eval.py": b"# original regression module\n",
        "src/PIL/_version.py": b'__version__ = "13.0.0"\n',
        "PKG-INFO": b"Metadata-Version: 2.4\nName: pillow\nVersion: 13.0.0\n",
        "src/pillow.egg-info/PKG-INFO": b"Name: pillow\nVersion: 13.0.0\n",
        "unchanged.txt": b"preserved\n",
    }
    patched = dict(files)
    patched["src/_imagingmath.c"] = b"/* reviewed implementation */\n"
    patched["Tests/test_imagemath_lambda_eval.py"] = b"# reviewed regression module\n"
    patch_text = f"From {builder.UPSTREAM_COMMIT} Mon Sep 17 00:00:00 2001\n\n"
    for name in sorted(builder.OFFICIAL_FILES):
        patch_text += f"diff --git a/{name} b/{name}\n"
        patch_text += "".join(difflib.unified_diff(
            files[name].decode().splitlines(keepends=True),
            patched[name].decode().splitlines(keepends=True),
            fromfile=f"a/{name}", tofile=f"b/{name}",
        ))
    patch = tmp_path / "reviewed.patch"
    patch.write_text(patch_text)
    for name in builder.VERSION_FILES:
        patched[name] = patched[name].replace(b"13.0.0", b"13.0.0+omd.1")
    sdist = tar_fixture(tmp_path / "source.tar.gz", [
        (f"pillow-13.0.0/{name}", data, tarfile.REGTYPE) for name, data in files.items()
    ])
    manifest = {
        "schema_version": 1,
        "base_version": "13.0.0",
        "version": "13.0.0+omd.1",
        "advisory_id": "CVE-2026-137940",
        "sdist": {"sha256": builder.sha256(sdist)},
        "patch": {"sha256": builder.sha256(patch), "commit": builder.UPSTREAM_COMMIT},
        "archive": {"sha256": "a" * 64, "filename": "pillow-13.0.0+omd.1.tar.gz"},
        "patched_files": {
            name: digest(data) for name, data in patched.items() if data != files[name]
        },
    }
    return sdist, patch, manifest, files, patched


def test_reviewed_patch_and_all_version_metadata_are_applied(source_inputs, tmp_path):
    sdist, patch, manifest, files, patched = source_inputs
    source = builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    assert source.name == "pillow-13.0.0+omd.1"
    assert {name: (source / name).read_bytes() for name in files} == patched
    assert (source / "LICENSE").read_bytes() == files["LICENSE"]


def test_parent_git_environment_cannot_redirect_patch(source_inputs, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent-git-directory"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "unrelated-work-tree"))
    sdist, patch, manifest, _, _ = source_inputs
    source = builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    assert (source / "src/_imagingmath.c").read_bytes() == b"/* reviewed implementation */\n"


@pytest.mark.parametrize("field,value", [
    ("base_version", "12.3.0"), ("version", "13.0.0"),
    ("advisory_id", "CVE-other"), ("schema_version", 2),
])
def test_manifest_rejects_wrong_identity(source_inputs, tmp_path, field, value):
    manifest = source_inputs[2]
    manifest[field] = value
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    with pytest.raises(builder.BackportError, match="identity"):
        builder.load_manifest(path)


def test_manifest_rejects_extra_allowed_change(source_inputs, tmp_path):
    manifest = source_inputs[2]
    manifest["patched_files"]["unexpected.py"] = "a" * 64
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    with pytest.raises(builder.BackportError, match="allowlist"):
        builder.load_manifest(path)


@pytest.mark.parametrize("damage", ["wrong_commit", "archive_escape", "incomplete_hash"])
def test_manifest_rejects_broken_provenance(source_inputs, tmp_path, damage):
    manifest = source_inputs[2]
    if damage == "wrong_commit":
        manifest["patch"]["commit"] = "0" * 40
    elif damage == "archive_escape":
        manifest["archive"]["filename"] = "../outside.tar.gz"
    else:
        manifest["archive"]["sha256"] = ""
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    with pytest.raises(builder.BackportError):
        builder.load_manifest(path)


def test_extraction_size_is_bounded_before_writes(source_inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "MAX_EXTRACTED", 1)
    with pytest.raises(builder.BackportError, match="size limit"):
        builder.extract_source(source_inputs[0], tmp_path / "output", "pillow-13.0.0")
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("input_name", ["source", "patch"])
def test_changed_download_is_rejected_before_extraction(source_inputs, tmp_path, input_name):
    sdist, patch, manifest, _, _ = source_inputs
    path = sdist if input_name == "source" else patch
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(builder.BackportError, match="SHA256 mismatch"):
        builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    assert not (tmp_path / "extracted").exists()


def test_missing_license_rejects_source_before_patch(source_inputs, tmp_path):
    _, patch, manifest, files, _ = source_inputs
    sdist = tar_fixture(tmp_path / "missing-license.tar.gz", [
        (f"pillow-13.0.0/{name}", data, tarfile.REGTYPE)
        for name, data in files.items() if name != "LICENSE"
    ])
    manifest["sdist"]["sha256"] = builder.sha256(sdist)
    with pytest.raises(builder.BackportError, match="missing its license"):
        builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)


def test_patch_outside_official_file_scope_is_rejected(source_inputs, tmp_path):
    sdist, patch, manifest, _, _ = source_inputs
    patch.write_text(patch.read_text().replace("src/_imagingmath.c", "src/unreviewed.c"))
    manifest["patch"]["sha256"] = builder.sha256(patch)
    with pytest.raises(builder.BackportError, match="exactly its two reviewed files"):
        builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)


@pytest.mark.parametrize("name,data,kind", [
    ("/pillow-13.0.0/absolute", b"bad", tarfile.REGTYPE),
    ("pillow-13.0.0/../../escape", b"bad", tarfile.REGTYPE),
    ("other-root/file", b"bad", tarfile.REGTYPE),
    ("pillow-13.0.0/back\\slash", b"bad", tarfile.REGTYPE),
    ("pillow-13.0.0/link", "../../escape", tarfile.SYMTYPE),
    ("pillow-13.0.0/link", "pillow-13.0.0/file", tarfile.LNKTYPE),
    ("pillow-13.0.0/pipe", b"", tarfile.FIFOTYPE),
])
def test_unsafe_archive_members_are_rejected_before_writes(tmp_path, name, data, kind):
    archive = tar_fixture(tmp_path / "unsafe.tar.gz", [(name, data, kind)])
    with pytest.raises(builder.BackportError, match="Unsafe"):
        builder.extract_source(archive, tmp_path / "output", "pillow-13.0.0")
    assert not (tmp_path / "output").exists()


def test_duplicate_archive_member_is_rejected(tmp_path):
    archive = tar_fixture(tmp_path / "duplicate.tar.gz", [
        ("pillow-13.0.0/file", b"first", tarfile.REGTYPE),
        ("pillow-13.0.0/file", b"second", tarfile.REGTYPE),
    ])
    with pytest.raises(builder.BackportError, match="duplicate"):
        builder.extract_source(archive, tmp_path / "output", "pillow-13.0.0")


def test_extraction_never_reuses_existing_destination(source_inputs, tmp_path):
    destination = tmp_path / "output"
    destination.mkdir()
    (destination / "preserve").write_text("untouched")
    with pytest.raises(builder.BackportError, match="must be new"):
        builder.extract_source(source_inputs[0], destination, "pillow-13.0.0")
    assert (destination / "preserve").read_text() == "untouched"


@pytest.mark.parametrize("damage", ["extra", "removed", "modified", "license", "wrong_hash"])
def test_unreviewed_tree_changes_are_rejected(source_inputs, tmp_path, damage):
    sdist, patch, manifest, original, _ = source_inputs
    source = builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    if damage == "extra":
        (source / "extra.py").write_text("unexpected")
    elif damage == "removed":
        (source / "unchanged.txt").unlink()
    elif damage == "modified":
        (source / "unchanged.txt").write_text("unexpected")
    elif damage == "license":
        (source / "LICENSE").write_text("missing attribution")
    else:
        manifest = copy.deepcopy(manifest)
        manifest["patched_files"]["src/_imagingmath.c"] = "0" * 64
    with pytest.raises(builder.BackportError):
        builder.validate_tree(source, {k: digest(v) for k, v in original.items()}, manifest)


@pytest.mark.parametrize("original", [b"Version: wrong\n", b"Version: 13.0.0\nVersion: 13.0.0\n"])
def test_version_replacement_requires_exactly_one_original_field(tmp_path, original):
    source = tmp_path / "source"
    (source / "src/PIL").mkdir(parents=True)
    (source / "src/PIL/_version.py").write_text('__version__ = "13.0.0"\n')
    (source / "PKG-INFO").write_bytes(original)
    with pytest.raises(builder.BackportError, match="version metadata"):
        builder.set_local_version(source, "13.0.0", "13.0.0+omd.1")


def test_canonical_archive_ignores_source_mtime(source_inputs, tmp_path):
    sdist, patch, manifest, _, _ = source_inputs
    source = builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    first = tmp_path / "first.tar.gz"
    first_digest = builder.create_archive(source, first)
    for path in source.rglob("*"):
        os.utime(path, (1000000000, 1000000000))
    second = tmp_path / "second.tar.gz"
    assert builder.create_archive(source, second) == first_digest
    assert first.read_bytes() == second.read_bytes()
    with tarfile.open(first) as archive:
        assert all(member.mtime == 0 and member.uid == 0 and member.gid == 0
                   for member in archive.getmembers())


def test_canonical_archive_rejects_links(source_inputs, tmp_path):
    sdist, patch, manifest, _, _ = source_inputs
    source = builder.prepare_source(sdist, patch, tmp_path / "extracted", manifest)
    (source / "link").symlink_to(source / "LICENSE")
    with pytest.raises(builder.BackportError, match="Unsupported archive input"):
        builder.create_archive(source, tmp_path / "out.tar.gz")


def test_insecure_download_url_is_rejected_without_writes(tmp_path):
    destination = tmp_path / "download"
    with pytest.raises(builder.BackportError, match="HTTPS"):
        builder.fetch_verified("http://example.invalid/source", "a" * 64, destination)
    assert not destination.exists()


def test_failed_download_digest_removes_unverified_file(tmp_path, monkeypatch):
    class Response(io.BytesIO):
        url = "https://example.invalid/source"

    monkeypatch.setattr(builder.urllib.request, "urlopen", lambda *a, **k: Response(b"altered"))
    destination = tmp_path / "download"
    with pytest.raises(builder.BackportError, match="SHA256 mismatch"):
        builder.fetch_verified("https://example.invalid/source", "a" * 64, destination)
    assert not destination.exists()
