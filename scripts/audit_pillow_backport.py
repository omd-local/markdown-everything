"""Verify one time-limited Pillow backport without discarding scanner findings.

The trusted boundary is the reviewed source/patch, controlled installer/compiler,
fresh private pip cache, and wheel identity frozen immediately after installation.
This is not a claim about a compromised runner or a malicious compiler. Raw audit
reports remain unchanged; the separate decision covers only the exact backport.
"""

from __future__ import annotations

import argparse
import base64
import csv
import email.parser
import hashlib
import importlib.machinery
import importlib.metadata
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

VERSION = "13.0.0+omd.1"
BASE_VERSION = "13.0.0"
ADVISORY = "CVE-2026-137940"
ALIASES = {ADVISORY, "GHSA-rr9w-vmjp-9cg9"}
EXPIRY = "2027-01-13T00:00:00Z"
SOURCE_SHA = "cdcd1ba258178f7356d74170c9a81ba4eab6a5d55748bc402a5a2a6fe6be3510"
PATCH_SHA = "53975af1d4e10057ac91a745343b91dc259d60ce4ee101f68459c107fedce035"
FIX_COMMIT = "f1d7ae17507a9131ee5f7599dd045a6ef4d40e08"
TEST_SHA = "8290812cf8b36c3bd5dea0fb49f0768d475a9d24627d85e8c9c4dc591ef450d3"
ARCHIVE_URL = (
    "https://github.com/omd-local/markdown-everything/releases/download/"
    "pillow-13.0.0-omd.1/pillow-13.0.0%2Bomd.1.tar.gz"
)
DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "packaging/pillow-backport/manifest.json"


class PolicyError(RuntimeError):
    """An incomplete or contradictory evidence chain must not pass."""


def require(condition, message):
    if not condition:
        raise PolicyError(message)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require_hash(path, expected, label):
    require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected), f"Invalid {label} hash")
    require(Path(path).is_file() and not Path(path).is_symlink(), f"Missing or linked {label}")
    actual = sha256(path)
    require(actual == expected, f"{label} hash mismatch")
    return actual


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PolicyError(f"Missing or malformed JSON: {path}") from exc


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def check_expiry(value, now=None):
    require(value == EXPIRY, "Unexpected remediation expiry")
    expires = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require((now or datetime.now(timezone.utc)) < expires, "Temporary Pillow remediation policy expired")


def load_manifest(path):
    manifest = read_json(path)
    require(isinstance(manifest, dict), "Invalid source manifest")
    require(manifest.get("schema_version") == 1, "Unexpected manifest schema")
    require(manifest.get("version") == VERSION and manifest.get("base_version") == BASE_VERSION, "Wrong backport identity")
    require(manifest.get("advisory_id") == ADVISORY, "Wrong backport advisory")
    require(set(manifest.get("aliases", [])) <= ALIASES, "Unexpected advisory alias")
    check_expiry(manifest.get("expires_utc"))
    require(manifest.get("sdist", {}).get("sha256") == SOURCE_SHA, "Wrong upstream source hash")
    require(manifest.get("patch", {}).get("sha256") == PATCH_SHA, "Wrong official patch hash")
    require(manifest.get("patch", {}).get("commit") == FIX_COMMIT, "Wrong official fix commit")
    require(manifest.get("patched_files", {}).get("Tests/test_imagemath_lambda_eval.py") == TEST_SHA, "Wrong upstream regression identity")
    require(manifest.get("archive", {}).get("filename") == f"pillow-{VERSION}.tar.gz", "Wrong downstream archive filename")
    require(normalize_url(manifest["archive"].get("url", "")) == normalize_url(ARCHIVE_URL), "Wrong downstream archive URL")
    require(re.fullmatch(r"[0-9a-f]{64}", manifest["archive"].get("sha256", "")), "Missing downstream archive hash")
    return manifest


def normalize_url(url):
    return urllib.parse.unquote(urllib.parse.urldefrag(url)[0])


def archive_hash(info):
    require(isinstance(info, dict), "Missing archive origin")
    hashes = info.get("hashes", {})
    require(isinstance(hashes, dict), "Malformed archive hashes")
    modern = hashes.get("sha256")
    legacy = info.get("hash")
    if legacy is not None:
        require(isinstance(legacy, str) and legacy.startswith("sha256="), "Unexpected archive hash algorithm")
        legacy = legacy.removeprefix("sha256=")
    require(not (modern and legacy and modern != legacy), "Conflicting archive hashes")
    result = modern or legacy
    require(isinstance(result, str) and re.fullmatch(r"[0-9a-f]{64}", result), "Missing source archive SHA256")
    return result


def expected_origin(manifest, source_archive):
    if source_archive:
        require_hash(source_archive, manifest["archive"]["sha256"], "source archive")
        return Path(source_archive).resolve().as_uri()
    return manifest["archive"]["url"]


def find_wheel(cache_dir, manifest, source_url):
    cache = Path(cache_dir).resolve()
    require(cache.is_dir(), "Private pip cache is missing")
    wheels = [p for p in cache.rglob("*.whl") if p.name.lower().startswith("pillow-")]
    require(len(wheels) == 1, f"Expected one retained Pillow wheel, found {len(wheels)}")
    wheel = wheels[0]
    require(not wheel.is_symlink() and wheel.resolve().is_relative_to(cache), "Linked or escaping cached wheel")
    origin_path = wheel.parent / "origin.json"
    require(origin_path.is_file() and not origin_path.is_symlink(), "Missing wheel origin.json")
    origin = read_json(origin_path)
    require(normalize_url(origin.get("url", "")) == normalize_url(source_url), "Wrong wheel source origin URL")
    require(archive_hash(origin.get("archive_info")) == manifest["archive"]["sha256"], "Wrong wheel source origin hash")
    return wheel, origin_path


def freeze_wheel(cache_dir, manifest_path, manifest, source_archive, output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    identity_path = output / "wheel-identity.json"
    require(not identity_path.exists(), "Frozen wheel identity already exists; refusing overwrite")
    source_url = expected_origin(manifest, source_archive)
    wheel, origin = find_wheel(cache_dir, manifest, source_url)
    identity = {
        "schema_version": 1,
        "source_url": source_url,
        "source_sha256": manifest["archive"]["sha256"],
        "manifest_sha256": sha256(manifest_path),
        "wheel_path": str(wheel.resolve()),
        "wheel_sha256": sha256(wheel),
        "origin_sha256": sha256(origin),
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    # CI uploads the output directory, not the transient pip cache. Keep the
    # exact wheel and origin beside the independent identity for later review.
    retained = output / "retained-wheel"
    retained.mkdir(exist_ok=False)
    for original, destination, expected, label in (
        (wheel, retained / wheel.name, identity["wheel_sha256"], "retained artifact wheel"),
        (origin, retained / "origin.json", identity["origin_sha256"], "retained artifact origin"),
    ):
        with original.open("rb") as source, destination.open("xb") as target:
            shutil.copyfileobj(source, target)
        require_hash(destination, expected, label)
    # Exclusive creation prevents accidental refreezing after a failed probe.
    with identity_path.open("x", encoding="utf-8") as stream:
        json.dump(identity, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return identity


def checked_wheel(cache_dir, manifest_path, manifest, source_archive, output_dir):
    identity = read_json(Path(output_dir) / "wheel-identity.json")
    require(identity.get("schema_version") == 1, "Wrong wheel identity schema")
    source_url = expected_origin(manifest, source_archive)
    require(normalize_url(identity.get("source_url", "")) == normalize_url(source_url), "Frozen source URL mismatch")
    require(identity.get("source_sha256") == manifest["archive"]["sha256"], "Frozen source hash mismatch")
    require_hash(manifest_path, identity.get("manifest_sha256"), "reviewed manifest")
    wheel, origin = find_wheel(cache_dir, manifest, source_url)
    require(str(wheel.resolve()) == identity.get("wheel_path"), "Frozen wheel path mismatch")
    require_hash(wheel, identity.get("wheel_sha256"), "retained wheel")
    require_hash(origin, identity.get("origin_sha256"), "wheel origin")
    retained = Path(output_dir) / "retained-wheel"
    require_hash(retained / wheel.name, identity.get("wheel_sha256"), "retained artifact wheel")
    require_hash(retained / "origin.json", identity.get("origin_sha256"), "retained artifact origin")
    return wheel, identity, source_url


def safe_member(name):
    path = PurePosixPath(name)
    require(name and "\\" not in name and not path.is_absolute() and ".." not in path.parts, "Unsafe archive member")
    return path


def checked_record(zf):
    names = zf.namelist()
    require(len(names) == len(set(names)), "Duplicate wheel members")
    for name in names:
        safe_member(name)
    records = [name for name in names if name.endswith(".dist-info/RECORD")]
    require(len(records) == 1, "Missing or ambiguous wheel RECORD")
    rows = list(csv.reader(io.StringIO(zf.read(records[0]).decode("utf-8"))))
    require(all(len(row) == 3 for row in rows), "Malformed wheel RECORD")
    indexed = {row[0]: row[1:] for row in rows}
    require(len(indexed) == len(rows) and set(indexed) == set(names), "Wheel RECORD coverage mismatch")
    for name, (digest, size) in indexed.items():
        if name == records[0]:
            require(digest == size == "", "Unexpected wheel RECORD self-hash")
            continue
        payload = zf.read(name)
        expected = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
        require(digest == expected and size == str(len(payload)), f"Wheel RECORD mismatch: {name}")
    return indexed


def installed_inventory():
    inventory, editable = {}, set()
    for distribution in importlib.metadata.distributions():
        name = canonical_name(distribution.metadata["Name"])
        require(name not in inventory, f"Duplicate installed distribution: {name}")
        inventory[name] = distribution.version
        direct = distribution.read_text("direct_url.json")
        if direct:
            info = json.loads(direct)
            if info.get("dir_info", {}).get("editable") is True:
                editable.add(name)
    return inventory, editable


def verify_installed_wheel(wheel, manifest, source_url):
    from packaging.tags import parse_tag, sys_tags
    from packaging.utils import parse_wheel_filename

    distribution = importlib.metadata.distribution("pillow")
    require(distribution.version == VERSION, "Installed Pillow metadata version mismatch")
    direct = distribution.read_text("direct_url.json")
    require(direct, "Installed Pillow has no direct_url.json")
    direct = json.loads(direct)
    require(normalize_url(direct.get("url", "")) == normalize_url(source_url), "Installed Pillow origin URL mismatch")
    require(archive_hash(direct.get("archive_info")) == manifest["archive"]["sha256"], "Installed Pillow source hash mismatch")
    name, version, _, tags = parse_wheel_filename(wheel.name)
    require(str(name) == "pillow" and str(version) == VERSION, "Retained wheel version mismatch")
    require(set(tags).intersection(sys_tags()), "Retained wheel tags are incompatible with this interpreter")
    root = Path(distribution.locate_file("")).resolve()
    with zipfile.ZipFile(wheel) as zf:
        records = checked_record(zf)
        metadata_names = [n for n in records if n.endswith(".dist-info/METADATA")]
        require(len(metadata_names) == 1, "Ambiguous wheel metadata")
        metadata = email.parser.BytesParser().parsebytes(zf.read(metadata_names[0]))
        require(canonical_name(metadata["Name"]) == "pillow" and metadata["Version"] == VERSION, "Wheel metadata identity mismatch")
        wheel_metadata_name = metadata_names[0].removesuffix("METADATA") + "WHEEL"
        require(wheel_metadata_name in records, "Missing wheel tag metadata")
        wheel_metadata = email.parser.BytesParser().parsebytes(zf.read(wheel_metadata_name))
        declared_tags = set()
        for tag in wheel_metadata.get_all("Tag", []):
            declared_tags.update(parse_tag(tag))
        require(declared_tags == set(tags), "Wheel filename and metadata tags disagree")
        # All installed package/library payloads are checked against the frozen
        # wheel, independent of a potentially rewritten installed RECORD.
        checked = []
        for name in records:
            if ".dist-info/" in name:
                continue
            installed = Path(distribution.locate_file(name))
            require(installed.resolve().is_relative_to(root) and not installed.is_symlink(), f"Escaping installed wheel payload: {name}")
            require(installed.is_file() and installed.read_bytes() == zf.read(name), f"Installed wheel payload mismatch: {name}")
            checked.append(name)
        import PIL
        from PIL import ImageMath, _imaging, _imagingmath

        require(PIL.__version__ == VERSION and _imaging.PILLOW_VERSION == VERSION, "Pillow runtime/compiled version mismatch")
        modules = {"PIL": PIL, "PIL.ImageMath": ImageMath, "PIL._imaging": _imaging, "PIL._imagingmath": _imagingmath}
        module_evidence = {}
        for name, module in modules.items():
            actual = Path(module.__file__).resolve()
            relative = actual.relative_to(root).as_posix() if actual.is_relative_to(root) else ""
            require(relative in checked, f"Imported module is outside the retained wheel: {name}")
            require(actual.read_bytes() == zf.read(relative), f"Imported module differs from retained wheel: {name}")
            if name in {"PIL._imaging", "PIL._imagingmath"}:
                require(isinstance(module.__loader__, importlib.machinery.ExtensionFileLoader), f"Imported module is not a C extension: {name}")
            module_evidence[name] = {"path": str(actual), "sha256": sha256(actual), "wheel_member": relative}
    return {"version": VERSION, "compiled_version": _imaging.PILLOW_VERSION, "modules": module_evidence, "wheel_tags": sorted(map(str, tags)), "verified_payload_count": len(checked)}


def run_logged(command, output_dir, name, *, cwd=None):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=600, check=False)
    (output / f"{name}.stdout").write_text(result.stdout, encoding="utf-8")
    (output / f"{name}.stderr").write_text(result.stderr, encoding="utf-8")
    write_json(output / f"{name}.command.json", {"command": command, "cwd": str(cwd) if cwd else None, "exit_code": result.returncode})
    return result


def regression_file(manifest, source_archive, output_dir):
    output = Path(output_dir)
    archive = Path(source_archive) if source_archive else output / manifest["archive"]["filename"]
    if not source_archive:
        request = urllib.request.Request(manifest["archive"]["url"], headers={"User-Agent": "OMD-Pillow-backport-verifier/1"})
        with urllib.request.urlopen(request, timeout=90) as response, archive.open("wb") as stream:
            count = 0
            while block := response.read(1024 * 1024):
                count += len(block)
                require(count <= 60 * 1024 * 1024, "Source archive exceeds expected size")
                stream.write(block)
    require_hash(archive, manifest["archive"]["sha256"], "source archive")
    with tarfile.open(archive, "r:gz") as tf:
        members = tf.getmembers()
        for member in members:
            safe_member(member.name)
            require(member.isfile() or member.isdir(), "Linked or special source archive member")
        expected_name = f"pillow-{VERSION}/Tests/test_imagemath_lambda_eval.py"
        candidates = [m for m in members if m.name == expected_name]
        require(len(candidates) == 1 and candidates[0].isfile(), "Missing upstream regression file")
        payload = tf.extractfile(candidates[0]).read()
    require(hashlib.sha256(payload).hexdigest() == TEST_SHA, "Upstream regression file hash mismatch")
    target = output / "test_official_imagemath.py"
    target.write_bytes(payload)
    return target


def verify_runtime(manifest, source_archive, output_dir):
    output = Path(output_dir).resolve()
    test_file = regression_file(manifest, source_archive, output)
    result = run_logged([sys.executable, "-I", "-m", "pytest", "-c", os.devnull, "--noconftest", "-q", str(test_file), f"--junitxml={output / 'official-imagemath.xml'}"], output, "official-imagemath", cwd=output)
    require(result.returncode == 0, "Official installed ImageMath regression failed")
    root = ET.parse(output / "official-imagemath.xml").getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    require(sum(int(s.get("tests", "0")) for s in suites) == 26, "Official ImageMath regression count changed")
    require(all(int(s.get(key, "0")) == 0 for s in suites for key in ("failures", "errors", "skipped")), "Official ImageMath regressions were skipped or failed")
    codec_code = """import json
from pathlib import Path
from PIL import Image, features
results=[]
for fmt, mode in [('PNG','RGB'),('JPEG','RGB'),('TIFF','I'),('GIF','P'),('BMP','RGB')]:
    path=Path('codec-'+fmt.lower())
    image=Image.new(mode,(7,5),7 if mode in ('I','P') else (1,2,3))
    image.save(path,format=fmt)
    with Image.open(path) as actual:
        actual.load()
        assert actual.size == (7,5)
        results.append({'format':fmt,'mode':actual.mode,'size':actual.size})
print(json.dumps({'formats':results,'jpeg':features.check('jpg'),'zlib':features.check('zlib'),'libtiff':features.check('libtiff')}))
"""
    codecs = run_logged([sys.executable, "-I", "-c", codec_code], output, "normal-codecs", cwd=output)
    require(codecs.returncode == 0, "Normal image codec regression failed")
    normal_codecs = json.loads(codecs.stdout)
    require(isinstance(normal_codecs, dict), "Malformed normal image codec report")
    for feature in ("jpeg", "zlib", "libtiff"):
        require(normal_codecs.get(feature) is True, f"Required native image codec unavailable or invalid: {feature}")
    require(run_logged([sys.executable, "-m", "pip", "check"], output, "pip-check").returncode == 0, "Installed dependency check failed")
    return {"official_tests_passed": 26, "normal_codecs": normal_codecs}


def canonical_name(name):
    require(isinstance(name, str) and bool(name), "Missing dependency name")
    return re.sub(r"[-_.]+", "-", name).lower()


def dependency_map(report):
    require(isinstance(report, dict) and isinstance(report.get("dependencies"), list) and report["dependencies"], "Missing audit dependencies")
    dependencies = {}
    for dependency in report["dependencies"]:
        require(isinstance(dependency, dict), "Malformed audit dependency")
        name = canonical_name(dependency.get("name"))
        require(name not in dependencies, f"Duplicate audit dependency: {name}")
        dependencies[name] = dependency
    return dependencies


def known_vulnerability(vulnerability):
    require(isinstance(vulnerability, dict), "Malformed vulnerability")
    require(vulnerability.get("id") in ALIASES, "Unexpected Pillow vulnerability; not remediated")
    aliases = vulnerability.get("aliases", [])
    require(isinstance(aliases, list) and all(alias in ALIASES for alias in aliases), "Unexpected Pillow advisory alias")
    require(vulnerability.get("fix_versions") == [], "Official fixed Pillow version is available or fix data is missing; migrate upstream")


def evaluate_reports(raw, baseline, inventory, editable, profile, raw_code, base_code):
    """Evaluate coverage only; the caller must first verify the actual artifact."""
    require(profile in {"homebrew", "all"}, "Unknown audit profile")
    require(inventory.get("pillow") == VERSION, "Wrong installed Pillow version")
    require(raw_code in {0, 1} and base_code == 1, "Audit service failed or baseline coverage changed")
    dependencies = dependency_map(raw)
    require(set(dependencies) == set(inventory), "Audit omitted or invented installed dependencies")
    expected = {"markitdown", "pillow"} | ({"yt-dlp"} if profile == "all" else set())
    require(expected <= set(dependencies), "Missing required conversion-profile dependency")
    raw_findings = 0
    for name, dependency in dependencies.items():
        if "skip_reason" in dependency:
            if name == "omd":
                require(name in editable and dependency["skip_reason"] == "distribution marked as editable", "Unexpected editable audit skip")
            elif name == "pillow":
                require(dependency["skip_reason"] == f"Dependency not found on PyPI and could not be audited: pillow ({VERSION})", "Unexpected Pillow coverage gap")
            else:
                raise PolicyError(f"Unrelated dependency could not be audited: {name}")
            require("version" not in dependency and "vulns" not in dependency, "Conflicting skipped-dependency evidence")
            continue
        require(dependency.get("version") == inventory[name], f"Audited version does not match installation: {name}")
        vulnerabilities = dependency.get("vulns")
        require(isinstance(vulnerabilities, list), f"Missing vulnerability coverage: {name}")
        for vulnerability in vulnerabilities:
            require(name == "pillow", f"Unrelated vulnerability blocks release: {name}")
            known_vulnerability(vulnerability)
            raw_findings += 1
    require(raw_code == (1 if raw_findings else 0), "Raw audit exit code contradicts its findings")
    public = dependency_map(baseline)
    require(set(public) == {"pillow"}, "Unexpected public baseline dependencies")
    pillow = public["pillow"]
    require("skip_reason" not in pillow and pillow.get("version") == BASE_VERSION, "Public Pillow baseline was not audited")
    vulnerabilities = pillow.get("vulns")
    require(isinstance(vulnerabilities, list) and bool(vulnerabilities), "Public baseline advisory disappeared; policy requires review")
    for vulnerability in vulnerabilities:
        known_vulnerability(vulnerability)
    return {"raw_audit_clean": False, "installed_dependency_count": len(dependencies), "remediated_advisories": [ADVISORY], "public_baseline_version": BASE_VERSION}


def audit_environment(profile, output_dir):
    output = Path(output_dir).resolve()
    raw_path, base_path = output / "installed-audit.json", output / "public-base-audit.json"
    raw = run_logged([sys.executable, "-m", "pip_audit", "--local", "--skip-editable", "--progress-spinner", "off", "--format", "json", "--output", str(raw_path)], output, "installed-audit")
    requirements = output / "public-base-requirements.txt"
    requirements.write_text(f"pillow=={BASE_VERSION}\n", encoding="utf-8")
    baseline = run_logged([sys.executable, "-m", "pip_audit", "--disable-pip", "--no-deps", "-r", str(requirements), "--progress-spinner", "off", "--format", "json", "--output", str(base_path)], output, "public-base-audit")
    inventory, editable = installed_inventory()
    write_json(output / "installed-inventory.json", {"distributions": inventory, "editable": sorted(editable)})
    return evaluate_reports(read_json(raw_path), read_json(base_path), inventory, editable, profile, raw.returncode, baseline.returncode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("homebrew", "all"))
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--source-archive", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--freeze-wheel", action="store_true")
    args = parser.parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    decision = {"status": "blocked", "raw_audit_clean": False, "trusted_boundary": "reviewed source, controlled compiler/runner, fresh private cache, previously frozen wheel"}
    try:
        require(not args.source_archive or args.verify_only, "Local source archive is only allowed for source-build verification")
        require(args.verify_only or args.profile is not None, "Full audit requires a named production profile")
        manifest = load_manifest(args.manifest)
        if args.freeze_wheel:
            identity = freeze_wheel(args.cache_dir, args.manifest, manifest, args.source_archive, args.output_dir)
            print(json.dumps({"status": "wheel-identity-frozen", "wheel_sha256": identity["wheel_sha256"]}))
            return 0
        # Preserve scanner evidence even when later provenance/runtime checks
        # reject the installed artifact. It is never rewritten as a clean scan.
        audit_decision = None if args.verify_only else audit_environment(args.profile, args.output_dir)
        wheel, identity, source_url = checked_wheel(args.cache_dir, args.manifest, manifest, args.source_archive, args.output_dir)
        proof = verify_installed_wheel(wheel, manifest, source_url)
        proof["runtime"] = verify_runtime(manifest, args.source_archive, args.output_dir)
        proof["wheel_identity"] = identity
        proof["platform"] = {"os": platform.platform(), "cpu": platform.machine(), "python": sys.version, "executable": sys.executable, "abi": sysconfig.get_config_var("SOABI")}
        write_json(args.output_dir / "installed-artifact-proof.json", proof)
        decision["artifact_proof"] = "installed-artifact-proof.json"
        if args.verify_only:
            decision["status"] = "patched-artifact-verified"
        else:
            decision.update(audit_decision)
            decision["status"] = "patched-artifact-remediated"
        write_json(args.output_dir / "remediation-decision.json", decision)
        print(json.dumps(decision))
        return 0
    except Exception as exc:  # noqa: BLE001 - retain a blocked decision for unexpected verifier failures.
        decision["reason"] = f"{type(exc).__name__}: {exc}"
        write_json(args.output_dir / "remediation-decision.json", decision)
        print(decision["reason"], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
