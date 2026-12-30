"""Fail-closed contracts for the temporary, exact Pillow backport decision."""

import base64
import copy
import csv
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import sys
import types
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_pillow_backport.py"


@pytest.fixture
def audit():
    spec = importlib.util.spec_from_file_location("pillow_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def reports():
    inventory = {"omd": "0.3.0b6", "pillow": "13.0.0+omd.1", "markitdown": "0.1.10"}
    raw = {"dependencies": [
        {"name": "omd", "skip_reason": "distribution marked as editable"},
        {"name": "pillow", "skip_reason": "Dependency not found on PyPI and could not be audited: pillow (13.0.0+omd.1)"},
        {"name": "markitdown", "version": "0.1.10", "vulns": []},
    ]}
    base = {"dependencies": [{"name": "pillow", "version": "13.0.0", "vulns": [
        {"id": "CVE-2026-137940", "aliases": ["GHSA-rr9w-vmjp-9cg9"], "fix_versions": []}
    ]}]}
    return raw, base, inventory


def test_exact_reports_are_joined_only_after_artifact_verification(audit, reports):
    raw, base, inventory = reports
    result = audit.evaluate_reports(raw, base, inventory, {"omd"}, "homebrew", 0, 1)
    assert result["raw_audit_clean"] is False
    assert result["remediated_advisories"] == ["CVE-2026-137940"]
    assert raw["dependencies"][1]["skip_reason"]


@pytest.mark.parametrize("mutation", [
    "unrelated-vulnerability", "new-pillow-vulnerability", "unknown-alias", "unrelated-skip",
    "wrong-local-version", "wrong-skip-version", "missing-pillow", "missing-package",
    "extra-package", "duplicate-package", "not-editable", "empty-report", "malformed-vulns",
    "wrong-base-version", "base-skipped", "empty-baseline", "published-fix", "wrong-base-name",
    "audit-error", "base-error", "wrong-success-code", "all-missing-yt-dlp",
])
def test_reports_fail_closed(audit, reports, mutation):
    raw, base, inventory = copy.deepcopy(reports)
    editable, profile, raw_code, base_code = {"omd"}, "homebrew", 0, 1
    if mutation == "unrelated-vulnerability":
        raw["dependencies"][2]["vulns"] = [{"id": "CVE-2099-0001"}]
    elif mutation == "new-pillow-vulnerability":
        base["dependencies"][0]["vulns"].append({"id": "CVE-2099-0002", "fix_versions": []})
    elif mutation == "unknown-alias":
        base["dependencies"][0]["vulns"][0]["aliases"].append("CVE-2099-0002")
    elif mutation == "unrelated-skip":
        raw["dependencies"][2] = {"name": "markitdown", "skip_reason": "not available"}
    elif mutation == "wrong-local-version":
        inventory["pillow"] = "13.0.0"
    elif mutation == "wrong-skip-version":
        raw["dependencies"][1]["skip_reason"] = "Dependency not found on PyPI and could not be audited: pillow (13.0.0+other.1)"
    elif mutation == "missing-pillow":
        raw["dependencies"].pop(1)
    elif mutation == "missing-package":
        inventory["requests"] = "2.32.5"
    elif mutation == "extra-package":
        raw["dependencies"].append({"name": "unexpected", "version": "1", "vulns": []})
    elif mutation == "duplicate-package":
        raw["dependencies"].append(raw["dependencies"][2])
    elif mutation == "not-editable":
        editable = set()
    elif mutation == "empty-report":
        raw["dependencies"] = []
    elif mutation == "malformed-vulns":
        raw["dependencies"][2]["vulns"] = None
    elif mutation == "wrong-base-version":
        base["dependencies"][0]["version"] = "12.0.0"
    elif mutation == "base-skipped":
        base["dependencies"][0]["skip_reason"] = "network unavailable"
    elif mutation == "empty-baseline":
        base["dependencies"][0]["vulns"] = []
    elif mutation == "published-fix":
        base["dependencies"][0]["vulns"][0]["fix_versions"] = ["13.1.0"]
    elif mutation == "wrong-base-name":
        base["dependencies"][0]["name"] = "different"
    elif mutation == "audit-error":
        raw_code = 2
    elif mutation == "base-error":
        base_code = 2
    elif mutation == "wrong-success-code":
        raw_code = 1
    elif mutation == "all-missing-yt-dlp":
        profile = "all"
    with pytest.raises(audit.PolicyError):
        audit.evaluate_reports(raw, base, inventory, editable, profile, raw_code, base_code)


def test_expiry_fails_even_with_valid_other_evidence(audit):
    with pytest.raises(audit.PolicyError, match="expired"):
        audit.check_expiry("2027-01-13T00:00:00Z", datetime(2027, 1, 13, tzinfo=timezone.utc))


def test_expiry_is_fixed_and_cannot_be_extended_by_evidence(audit):
    with pytest.raises(audit.PolicyError, match="expiry"):
        audit.check_expiry("2099-01-01T00:00:00Z")


@pytest.mark.parametrize("member", ["../escape", "/absolute", "pillow/../../escape", "pillow\\escape"])
def test_archive_member_paths_reject_traversal(audit, member):
    with pytest.raises(audit.PolicyError):
        audit.safe_member(member)


def test_archive_hash_is_required(audit, tmp_path):
    archive = tmp_path / "archive.tar.gz"
    archive.write_bytes(b"not the reviewed source")
    with pytest.raises(audit.PolicyError, match="hash"):
        audit.require_hash(archive, "0" * 64, "source")


def test_source_origin_hashes_must_agree(audit):
    with pytest.raises(audit.PolicyError):
        audit.archive_hash({"hash": "sha256=" + "a" * 64, "hashes": {"sha256": "b" * 64}})


def test_missing_origin_hash_fails(audit):
    with pytest.raises(audit.PolicyError):
        audit.archive_hash({})


def test_changed_frozen_wheel_fails(audit, tmp_path):
    wheel = tmp_path / "pillow.whl"
    wheel.write_bytes(b"first build")
    frozen = audit.sha256(wheel)
    wheel.write_bytes(b"changed wheel")
    with pytest.raises(audit.PolicyError, match="hash"):
        audit.require_hash(wheel, frozen, "retained wheel")


@pytest.fixture
def runtime_evidence(audit, tmp_path, monkeypatch):
    """Exercise report acceptance separately from actual installed-runtime QA."""
    codecs = {
        "formats": [{"format": name} for name in ("PNG", "JPEG", "TIFF", "GIF", "BMP")],
        "jpeg": True,
        "zlib": True,
        "libtiff": True,
    }
    calls = []
    regression = tmp_path / "test_official_imagemath.py"
    regression.write_text("# Upstream execution is covered by installed-runtime QA.\n")
    monkeypatch.setattr(audit, "regression_file", lambda *_args: regression)

    def run_logged(_command, output_dir, name, **_kwargs):
        calls.append(name)
        if name == "official-imagemath":
            (Path(output_dir) / "official-imagemath.xml").write_text(
                '<testsuites><testsuite tests="26" failures="0" errors="0" skipped="0"/></testsuites>'
            )
        return types.SimpleNamespace(
            returncode=0,
            stdout=json.dumps(codecs) if name == "normal-codecs" else "",
        )

    monkeypatch.setattr(audit, "run_logged", run_logged)
    return codecs, calls


def test_runtime_evidence_retains_all_required_native_codecs(audit, runtime_evidence, tmp_path):
    codecs, calls = runtime_evidence
    proof = audit.verify_runtime({}, None, tmp_path)
    assert proof == {"official_tests_passed": 26, "normal_codecs": codecs}
    assert calls == ["official-imagemath", "normal-codecs", "pip-check"]


@pytest.mark.parametrize("feature", ["jpeg", "zlib", "libtiff"])
@pytest.mark.parametrize("damage", ["missing", "false", "number", "string", "null"])
def test_runtime_rejects_missing_or_malformed_required_native_codec(
    audit, runtime_evidence, tmp_path, feature, damage,
):
    codecs, _calls = runtime_evidence
    if damage == "missing":
        del codecs[feature]
    else:
        codecs[feature] = {"false": False, "number": 1, "string": "true", "null": None}[damage]
    with pytest.raises(audit.PolicyError, match=feature):
        audit.verify_runtime({}, None, tmp_path)


@pytest.fixture
def wheel_install(audit, tmp_path, monkeypatch):
    """Synthetic bytes test the comparator, never substitute for runtime QA."""
    from packaging.tags import sys_tags

    tag = next(sys_tags())
    root = tmp_path / "site-packages"
    root.mkdir()
    source_hash = "a" * 64
    source_url = "https://example.invalid/reviewed-source.tar.gz"
    suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
    prefix = "pillow-13.0.0+omd.1.dist-info/"
    payloads = {
        "PIL/__init__.py": b"# Pillow Python package\n",
        "PIL/ImageMath.py": b"# exact frozen Python module\n",
        "PIL/_imaging" + suffix: b"frozen compiled imaging bytes",
        "PIL/_imagingmath" + suffix: b"frozen compiled math bytes",
        prefix + "METADATA": b"Metadata-Version: 2.4\nName: pillow\nVersion: 13.0.0+omd.1\n",
        prefix + "WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {tag}\n".encode(),
    }
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name, payload in payloads.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
        writer.writerow([name, "sha256=" + digest, len(payload)])
    writer.writerow([prefix + "RECORD", "", ""])
    payloads[prefix + "RECORD"] = record.getvalue().encode()
    wheel = tmp_path / f"pillow-13.0.0+omd.1-{tag}.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, payload in payloads.items():
            archive.writestr(name, payload)
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)

    direct_url = {"url": source_url, "archive_info": {"hashes": {"sha256": source_hash}}}

    class Distribution:
        version = audit.VERSION

        def locate_file(self, path):
            return root / path

        def read_text(self, name):
            assert name == "direct_url.json"
            return json.dumps(direct_url)

    distribution = Distribution()
    monkeypatch.setattr(audit.importlib.metadata, "distribution", lambda name: distribution)
    modules = {}
    for name, relative in {
        "PIL": "PIL/__init__.py",
        "PIL.ImageMath": "PIL/ImageMath.py",
        "PIL._imaging": "PIL/_imaging" + suffix,
        "PIL._imagingmath": "PIL/_imagingmath" + suffix,
    }.items():
        module = types.ModuleType(name)
        module.__file__ = str(root / relative)
        module.__loader__ = importlib.machinery.ExtensionFileLoader(name, module.__file__)
        modules[name] = module
        monkeypatch.setitem(sys.modules, name, module)
    modules["PIL"].__version__ = audit.VERSION
    modules["PIL._imaging"].PILLOW_VERSION = audit.VERSION
    for name in ("ImageMath", "_imaging", "_imagingmath"):
        setattr(modules["PIL"], name, modules["PIL." + name])
    return {"wheel": wheel, "root": root, "manifest": {"archive": {"sha256": source_hash}}, "source_url": source_url, "direct_url": direct_url, "distribution": distribution, "modules": modules, "prefix": prefix}


def test_frozen_wheel_comparison_checks_both_extensions(audit, wheel_install):
    fixture = wheel_install
    proof = audit.verify_installed_wheel(fixture["wheel"], fixture["manifest"], fixture["source_url"])
    assert {"PIL._imaging", "PIL._imagingmath"} <= set(proof["modules"])
    assert proof["verified_payload_count"] == 4


@pytest.mark.parametrize("mutation", [
    "imagingmath", "imaging", "rewrite-record", "python-module", "source-shadow",
    "wrong-runtime-version", "wrong-compiled-version", "wrong-metadata-version",
    "wrong-origin-hash", "wrong-origin-url", "not-a-c-extension", "incompatible-tags",
    "metadata-tags", "retained-record",
])
def test_loaded_artifact_comparison_fails_closed(audit, wheel_install, mutation, tmp_path):
    fixture = wheel_install
    if mutation in {"imagingmath", "imaging", "rewrite-record"}:
        name = "PIL._imaging" if mutation == "imaging" else "PIL._imagingmath"
        target = Path(fixture["modules"][name].__file__)
        target.write_bytes(b"changed extension")
        if mutation == "rewrite-record":
            # Even a new installed RECORD agreeing with changed bytes is not
            # independent evidence and must not hide the frozen-wheel mismatch.
            (fixture["root"] / (fixture["prefix"] + "RECORD")).write_text("a rewritten installed record")
    elif mutation == "python-module":
        Path(fixture["modules"]["PIL.ImageMath"].__file__).write_bytes(b"changed ImageMath implementation")
    elif mutation == "source-shadow":
        shadow = tmp_path / "checkout" / "_imagingmath.so"
        shadow.parent.mkdir()
        shadow.write_bytes(b"frozen compiled math bytes")
        fixture["modules"]["PIL._imagingmath"].__file__ = str(shadow)
    elif mutation == "wrong-runtime-version":
        fixture["modules"]["PIL"].__version__ = "13.0.0"
    elif mutation == "wrong-compiled-version":
        fixture["modules"]["PIL._imaging"].PILLOW_VERSION = "13.0.0"
    elif mutation == "wrong-metadata-version":
        fixture["distribution"].version = "13.0.0"
    elif mutation == "wrong-origin-hash":
        fixture["direct_url"]["archive_info"]["hashes"]["sha256"] = "b" * 64
    elif mutation == "wrong-origin-url":
        fixture["direct_url"]["url"] = "https://example.invalid/unreviewed.tar.gz"
    elif mutation == "not-a-c-extension":
        fixture["modules"]["PIL._imagingmath"].__loader__ = None
    elif mutation == "incompatible-tags":
        target = fixture["wheel"].with_name("pillow-13.0.0+omd.1-cp999-cp999-impossible.whl")
        fixture["wheel"].rename(target)
        fixture["wheel"] = target
    elif mutation in {"metadata-tags", "retained-record"}:
        with zipfile.ZipFile(fixture["wheel"]) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}
        key = fixture["prefix"] + ("WHEEL" if mutation == "metadata-tags" else "RECORD")
        payloads[key] = b"Tag: cp999-cp999-impossible\n" if mutation == "metadata-tags" else b"invalid-record"
        with zipfile.ZipFile(fixture["wheel"], "w") as archive:
            for name, payload in payloads.items():
                archive.writestr(name, payload)
    with pytest.raises(audit.PolicyError):
        audit.verify_installed_wheel(fixture["wheel"], fixture["manifest"], fixture["source_url"])


@pytest.mark.parametrize("mutation", ["missing", "multiple", "missing-origin", "wrong-origin"])
def test_wheel_origin_must_be_unique_and_match(audit, tmp_path, mutation):
    manifest = {"archive": {"sha256": "a" * 64}}
    cache = tmp_path / "private-cache"
    cache.mkdir()
    source_url = "https://example.invalid/reviewed.tar.gz"
    if mutation != "missing":
        (cache / "pillow-test.whl").write_bytes(b"wheel")
    if mutation == "multiple":
        (cache / "pillow-second.whl").write_bytes(b"wheel2")
    if mutation in {"multiple", "wrong-origin"}:
        (cache / "origin.json").write_text(json.dumps({"url": source_url, "archive_info": {"hashes": {"sha256": "b" * 64}}}))
    with pytest.raises(audit.PolicyError):
        audit.find_wheel(cache, manifest, source_url)


def test_freeze_retains_exact_artifacts_and_refuses_overwrite(audit, tmp_path):
    source_url = "https://example.invalid/reviewed.tar.gz"
    manifest = {"archive": {"sha256": "a" * 64, "url": source_url}}
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    cache = tmp_path / "private-cache"
    cache.mkdir()
    wheel = cache / "pillow-fixed.whl"
    wheel.write_bytes(b"exact compiled wheel bytes")
    origin = cache / "origin.json"
    origin.write_text(json.dumps({"url": source_url, "archive_info": {"hashes": {"sha256": "a" * 64}}}))
    output = tmp_path / "proof"
    identity = audit.freeze_wheel(cache, manifest_path, manifest, None, output)
    retained = output / "retained-wheel"
    assert (retained / wheel.name).read_bytes() == wheel.read_bytes()
    assert (retained / "origin.json").read_bytes() == origin.read_bytes()
    assert audit.sha256(retained / wheel.name) == identity["wheel_sha256"]
    assert audit.sha256(retained / "origin.json") == identity["origin_sha256"]
    assert audit.checked_wheel(cache, manifest_path, manifest, None, output)[0] == wheel
    with pytest.raises(audit.PolicyError, match="refusing overwrite"):
        audit.freeze_wheel(cache, manifest_path, manifest, None, output)
    (retained / wheel.name).write_bytes(b"modified artifact copy")
    with pytest.raises(audit.PolicyError, match="retained artifact wheel hash mismatch"):
        audit.checked_wheel(cache, manifest_path, manifest, None, output)
