"""Reproduce OMD's narrowly scoped Pillow source backport (no Python dependencies)."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
OFFICIAL_FILES = {"src/_imagingmath.c", "Tests/test_imagemath_lambda_eval.py"}
VERSION_FILES = {"src/PIL/_version.py", "PKG-INFO", "src/pillow.egg-info/PKG-INFO"}
UPSTREAM_COMMIT = "f1d7ae17507a9131ee5f7599dd045a6ef4d40e08"
MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_EXTRACTED = 256 * 1024 * 1024


class BackportError(RuntimeError):
    """An input or output did not match the reviewed source contract."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_digest(path: Path, expected: str) -> None:
    if sha256(path) != expected:
        raise BackportError(f"SHA256 mismatch: {path.name}")


def load_manifest(path: Path = MANIFEST) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != 1
        or manifest.get("base_version") != "13.0.0"
        or manifest.get("version") != "13.0.0+omd.1"
        or manifest.get("advisory_id") != "CVE-2026-137940"
        or manifest.get("patch", {}).get("commit") != UPSTREAM_COMMIT
        or manifest.get("archive", {}).get("filename") != "pillow-13.0.0+omd.1.tar.gz"
        or set(manifest.get("patched_files", {})) != OFFICIAL_FILES | VERSION_FILES
    ):
        raise BackportError("Unexpected backport identity or changed-file allowlist")
    digests = [manifest[item]["sha256"] for item in ("sdist", "patch", "archive")]
    digests += list(manifest["patched_files"].values())
    if not all(re.fullmatch(r"[0-9a-f]{64}", digest or "") for digest in digests):
        raise BackportError("The manifest must contain complete SHA256 identities")
    return manifest


def fetch_verified(url: str, expected: str, destination: Path) -> None:
    if not url.startswith("https://"):
        raise BackportError("Source downloads must use HTTPS")
    request = urllib.request.Request(url, headers={"User-Agent": "OMD-Pillow-backport/1"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            if not response.url.startswith("https://"):
                raise BackportError("Source download redirected outside HTTPS")
            with destination.open("xb") as output:
                count = 0
                while chunk := response.read(1024 * 1024):
                    count += len(chunk)
                    if count > MAX_DOWNLOAD:
                        raise BackportError("Source download exceeds the size limit")
                    output.write(chunk)
        verify_digest(destination, expected)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def extract_source(archive: Path, destination: Path, root_name: str) -> Path:
    """Extract only regular files/directories below one root, never archive links."""
    if destination.exists():
        raise BackportError("Extraction destination must be new")
    with tarfile.open(archive, "r:gz") as source:
        members = []
        names: set[str] = set()
        total = 0
        for member in source:
            if len(members) >= 20_000:
                raise BackportError("Unexpected source archive member count")
            members.append(member)
            path = PurePosixPath(member.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in member.name
                or not path.parts
                or path.parts[0] != root_name
                or not (member.isfile() or member.isdir())
                or member.name != path.as_posix()
                or member.name in names
            ):
                raise BackportError(f"Unsafe or duplicate archive member: {member.name}")
            names.add(member.name)
            total += member.size
            if member.size < 0 or total > MAX_EXTRACTED:
                raise BackportError("Source archive exceeds the extraction size limit")
        if not members:
            raise BackportError("Unexpected source archive member count")
        destination.mkdir(parents=True)
        for member in members:
            target = destination.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                target.chmod(0o755)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = source.extractfile(member)
                if stream is None:
                    raise BackportError(f"Missing archive file: {member.name}")
                with stream, target.open("xb") as output:
                    shutil.copyfileobj(stream, output)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
    return destination / root_name


def snapshot(source: Path) -> dict[str, str]:
    result = {}
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise BackportError(f"Unsupported source file: {path}")
        if path.is_file():
            result[path.relative_to(source).as_posix()] = sha256(path)
    return result


def set_local_version(source: Path, base_version: str, version: str) -> None:
    replacements = {
        "src/PIL/_version.py": (f'__version__ = "{base_version}"', f'__version__ = "{version}"'),
        "PKG-INFO": (f"Version: {base_version}\n", f"Version: {version}\n"),
        "src/pillow.egg-info/PKG-INFO": (
            f"Version: {base_version}\n", f"Version: {version}\n"
        ),
    }
    for name, (old, new) in replacements.items():
        path = source / name
        data = path.read_bytes()
        if data.count(old.encode()) != 1:
            raise BackportError(f"Unexpected original version metadata: {name}")
        path.write_bytes(data.replace(old.encode(), new.encode()))


def validate_tree(source: Path, original: dict[str, str], manifest: dict) -> dict[str, str]:
    current = snapshot(source)
    if set(current) != set(original):
        raise BackportError("The backport added or removed source files")
    changed = {name: digest for name, digest in current.items() if original[name] != digest}
    if changed != manifest["patched_files"]:
        raise BackportError("Source changes do not match the exact reviewed file hashes")
    if "LICENSE" not in current or current["LICENSE"] != original["LICENSE"]:
        raise BackportError("Pillow's license must be retained unchanged")
    return changed


def prepare_source(sdist: Path, patch: Path, destination: Path, manifest: dict) -> Path:
    verify_digest(sdist, manifest["sdist"]["sha256"])
    verify_digest(patch, manifest["patch"]["sha256"])
    source = extract_source(sdist, destination, f"pillow-{manifest['base_version']}")
    original = snapshot(source)
    if "LICENSE" not in original:
        raise BackportError("Upstream source is missing its license")
    patch_text = patch.read_text(encoding="utf-8")
    if not patch_text.startswith(f"From {UPSTREAM_COMMIT} "):
        raise BackportError("The patch does not identify the reviewed upstream commit")
    patch_files = re.findall(r"^diff --git a/(\S+) b/(\S+)$", patch_text, re.MULTILINE)
    if len(patch_files) != 2 or {a for a, b in patch_files if a == b} != OFFICIAL_FILES:
        raise BackportError("The official patch must change exactly its two reviewed files")
    git_environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    git_environment.update({
        "GIT_CEILING_DIRECTORIES": str(source.parent.resolve()),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    })
    for arguments in (["--check"], []):
        result = subprocess.run(
            ["git", "apply", "--whitespace=error-all", *arguments, str(patch.resolve())],
            cwd=source, env=git_environment, capture_output=True, text=True, check=False,
        )
        if result.returncode:
            raise BackportError(f"Official patch application failed: {result.stderr.strip()}")
    set_local_version(source, manifest["base_version"], manifest["version"])
    validate_tree(source, original, manifest)
    renamed = source.with_name(f"pillow-{manifest['version']}")
    source.rename(renamed)
    return renamed


def create_archive(source: Path, output: Path) -> str:
    """Canonical tar/gzip: sorted names, normalized ownership and fixed timestamps."""
    with (
        output.open("xb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive,
    ):
        for path in [source, *sorted(source.rglob("*"))]:
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise BackportError(f"Unsupported archive input: {path}")
            info = tarfile.TarInfo(path.relative_to(source.parent).as_posix())
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644
            if path.is_dir():
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            else:
                info.size = path.stat().st_size
                with path.open("rb") as content:
                    archive.addfile(info, content)
    return sha256(output)


def build(output: Path, manifest: dict) -> dict:
    if output.exists():
        raise BackportError("Build output directory must be new")
    upstream = output / "upstream"
    upstream.mkdir(parents=True)
    sdist = upstream / f"pillow-{manifest['base_version']}.tar.gz"
    patch = upstream / "official.patch"
    fetch_verified(manifest["sdist"]["url"], manifest["sdist"]["sha256"], sdist)
    fetch_verified(manifest["patch"]["url"], manifest["patch"]["sha256"], patch)
    source = prepare_source(sdist, patch, output / "source", manifest)
    archive = output / manifest["archive"]["filename"]
    archive_digest = create_archive(source, archive)
    verify_digest(archive, manifest["archive"]["sha256"])
    provenance = {
        "schema_version": 1,
        "version": manifest["version"],
        "base_version": manifest["base_version"],
        "sdist": manifest["sdist"],
        "patch": manifest["patch"],
        "patched_files": manifest["patched_files"],
        "archive": {**manifest["archive"], "sha256": archive_digest},
        "license_sha256": sha256(source / "LICENSE"),
    }
    (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    return provenance


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    try:
        provenance = build(args.output_dir.resolve(), load_manifest(args.manifest))
    except (BackportError, OSError, ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"Pillow backport rejected: {error}\n")
    print(json.dumps(provenance, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
