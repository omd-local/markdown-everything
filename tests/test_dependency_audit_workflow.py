"""Keep dependency auditing active for routine security checks and wheel builds."""

import copy
import json
import os
import re
import subprocess
import sys
import textwrap
import time
from itertools import product
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _case_source():
    shell = (ROOT / "scripts" / "pillow_source_case.sh").read_text()
    return shell.split("<<'PY'\n", 1)[1].removesuffix("PY\n")


def _case_namespace():
    namespace = {"__name__": "pillow_source_case_contract"}
    exec(compile(_case_source(), "pillow_source_case_embedded.py", "exec"), namespace)  # noqa: S102 - execute the actual checked-in payload
    return namespace


def _job(name):
    workflow = WORKFLOW.read_text()
    match = re.search(
        rf"^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
        workflow,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"Missing {name} job"
    return match.group("body")


def _upload_step(job, name):
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(?P<body>.*?)(?=^      - |\Z)",
        _job(job), re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"Missing {name} upload"
    body = match.group("body")
    assert "        uses: actions/upload-artifact@v4\n" in body
    return body


def test_dependency_audits_run_daily_and_on_code_changes():
    workflow = WORKFLOW.read_text()
    assert 'cron: "17 9 * * *"' in workflow
    assert "  pull_request:" in workflow
    assert "  workflow_dispatch:" in workflow
    assert "    branches: [main," in workflow
    assert "github.event_name != 'schedule'" not in _job("dependency-audit")
    assert "github.event_name != 'schedule'" not in _job("dependency-audit-profiles")
    assert "github.event_name != 'schedule'" in _job("test")
    assert "github.event_name != 'schedule'" in _job("wheel")


def test_audit_profiles_cover_homebrew_and_all_declared_conversion_extras():
    audit = _job("dependency-audit-profiles")
    assert "fail-fast: false" in audit
    assert "profile: [homebrew, all]" in audit
    assert "matrix.profile == 'homebrew'" in audit
    assert '".[audit,test]"' in audit
    assert '"markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2"' in audit
    assert 'Path("packaging/pillow-backport/manifest.json")' in audit
    assert "#sha256=" in audit
    assert "pillow>=13.0.0,<14" not in audit
    assert "matrix.profile == 'all'" in audit
    assert '".[all,audit,test]"' in audit
    assert 'find_spec("gradio") is None' in audit
    assert "Run the production converter regression suite" in audit
    assert 'OMD_REQUIRE_CONVERTER_SMOKE: "1"' in audit
    assert "run: python -m pytest -q" in audit


def test_audit_findings_and_incomplete_coverage_cannot_be_silently_accepted():
    audit = _job("dependency-audit-profiles")
    assert "python -m pip check" in audit
    assert "python scripts/audit_pillow_backport.py --profile" in audit
    assert '--cache-dir "$PIP_CACHE_DIR"' in audit
    assert '--output-dir "audit-evidence-${{ matrix.profile }}"' in audit
    assert "--verify-only" not in audit
    assert "--source-archive" not in audit
    assert audit.index("--freeze-wheel") < audit.index("      - name: Audit every dependency")
    assert "continue-on-error" not in audit
    assert "|| true" not in audit
    assert "--ignore-vuln" not in audit


def test_audit_reports_are_retained_without_granting_write_credentials():
    workflow = WORKFLOW.read_text()
    audit = _job("dependency-audit-profiles")
    assert "permissions:\n  contents: read" in workflow
    assert "persist-credentials: false" in audit
    assert "if: always()" in audit
    assert "uses: actions/upload-artifact@v4" in audit
    assert "audit-evidence-${{ matrix.profile }}/" in audit
    assert "if-no-files-found: warn" in audit
    assert "retention-days: 14" in audit


def test_wheel_build_stays_blocked_until_every_audit_profile_passes():
    wheel = _job("wheel")
    assert "needs: [disclosure-review, test, dependency-audit]" in wheel


def test_required_dependency_audit_check_keeps_a_stable_name():
    aggregate = _job("dependency-audit")
    assert "strategy:" not in aggregate
    assert "matrix:" not in aggregate
    assert "name:" not in aggregate.split("    steps:", 1)[0]
    assert "needs: [dependency-audit-profiles, pillow-source-builds, pillow-source-arm-bundle]" in aggregate
    assert "if: always()" in aggregate
    assert "continue-on-error" not in aggregate
    assert "contents: write" not in aggregate
    assert "needs['dependency-audit-profiles'].result" in aggregate
    assert "needs['pillow-source-builds'].result" in aggregate
    assert "needs['pillow-source-arm-bundle'].result" in aggregate


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
@pytest.mark.parametrize("build_result", ["success", "failure", "cancelled", "skipped", ""])
@pytest.mark.parametrize("arm_result", ["success", "failure", "cancelled", "skipped", ""])
def test_required_dependency_audit_check_rejects_any_unsuccessful_profile(result, build_result, arm_result):
    aggregate = _job("dependency-audit")
    step_name = "      - name: Require all dependency audit profiles\n"
    assert step_name in aggregate
    source = aggregate.split(step_name, 1)[1].split("        run: |\n", 1)[1]
    process = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", textwrap.dedent(source)],
        env={**os.environ, "AUDIT_RESULT": result, "PILLOW_BUILD_RESULT": build_result, "ARM_BUILD_RESULT": arm_result},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (process.returncode == 0) is (result == build_result == arm_result == "success")
    if result != "success":
        assert "Dependency audit profiles did not all pass" in process.stderr
    elif build_result != "success":
        assert "Patched Pillow source builds did not all pass" in process.stderr
    elif arm_result != "success":
        assert "Bundled ARM source builds did not all pass" in process.stderr



@pytest.mark.parametrize("exit_code", [0, 1, 17, 124])
def test_audit_policy_failure_propagates_to_the_workflow(tmp_path, exit_code):
    audit = _job("dependency-audit-profiles")
    step = audit.split("      - name: Audit every dependency and verify the installed backport\n", 1)[1]
    source = step.split("        run: |\n", 1)[1].split("      - name:", 1)[0]
    source = textwrap.dedent(source).replace("${{ matrix.profile }}", "homebrew")
    executable = tmp_path / "python"
    executable.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    executable.chmod(0o755)
    process = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", source],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "PIP_CACHE_DIR": str(tmp_path / "cache")},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == exit_code


def test_source_builds_verify_the_actual_installed_binary_on_every_declared_target():
    job = _job("pillow-source-builds")
    matrix = job.split("      matrix:\n", 1)[1].split("    steps:\n", 1)[0]
    axes = {}
    for name in ("os", "python-version"):
        match = re.search(rf"^        {name}: \[([^\]]+)\]$", matrix, re.MULTILINE)
        assert match is not None, f"Missing source-build matrix axis: {name}"
        axes[name] = [value.strip().strip('"') for value in match.group(1).split(",")]
        assert len(axes[name]) == len(set(axes[name]))
    targets = set(product(axes["os"], axes["python-version"]))
    for name in ("exclude", "include"):
        match = re.search(rf"^        {name}:\n((?:          .*\n)+)", matrix, re.MULTILINE)
        declared_rows = [] if match is None else re.findall(
            r'^          - os: ([\w-]+)\n            python-version: "([^"]+)"$',
            match.group(1), re.MULTILINE,
        )
        rows = set(declared_rows)
        assert len(declared_rows) == len(rows)
        if name == "exclude":
            assert rows <= targets
            targets.difference_update(rows)
        else:
            assert not rows & targets
            targets.update(rows)
    bundle = _job("pillow-source-arm-bundle")
    bundled_minors = re.findall(r'python-version: "(3\.\d+)"', bundle)
    assert len(bundled_minors) == len(set(bundled_minors)) == 3
    assert not targets & {("macos-15", minor) for minor in bundled_minors}
    targets.update(("macos-15", minor) for minor in bundled_minors)
    assert targets == {
        ("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.12"), ("ubuntu-latest", "3.13"),
        ("macos-15", "3.11"), ("macos-15", "3.12"), ("macos-15", "3.13"),
        ("macos-15-intel", "3.12"),
    }
    assert "fail-fast: false" in job
    assert "Select a fresh private wheel cache" in job
    source = _case_source()
    assert '["cmp", str(source), str(repeat)]' in source
    assert '[python, "-m", "pip", "install", "--no-deps",' in source
    assert 'command.append("--freeze-wheel")' in source
    assert '"--verify-only", "--source-archive"' in source
    assert 'repo / "scripts/audit_pillow_backport.py"' in source
    assert "continue-on-error" not in job
    assert "if: always()" in job


@pytest.mark.parametrize("minor", [None, "3.11", "3.12", "3.13"])
def test_source_evidence_uploads_retain_the_complete_case_inventory(minor):
    name = "Retain source build and installed binary evidence"
    if minor is None:
        body = _upload_step("pillow-source-builds", name)
        artifact = "pillow-backport-${{ matrix.os }}-py${{ matrix.python-version }}"
        path = "pillow-build-evidence/"
        condition = "always()"
    else:
        case = "arm" + minor.replace(".", "")
        body = _upload_step("pillow-source-arm-bundle", f"{name} ({minor})")
        artifact = f"pillow-backport-macos-15-py{minor}"
        path = f"${{{{ steps.{case}_bootstrap.outputs.evidence_dir }}}}"
        condition = f"always() && steps.{case}_bootstrap.outputs.case_root != '' && steps.{case}_bootstrap.outputs.evidence_dir != ''"
    assert f"        if: {condition}\n" in body
    assert body.split("        with:\n", 1)[1].strip() == "\n".join([
        f"name: {artifact}",
        f"          path: {path}",
        "          include-hidden-files: true",
        "          if-no-files-found: warn",
        "          retention-days: 30",
    ])


@pytest.mark.parametrize("job,name,inputs", [
    ("wheel", "Upload tested pull-request wheel", [
        "name: omd-engine-pr-wheel", "path: dist/pr-candidate/",
        "if-no-files-found: error", "retention-days: 14",
    ]),
    ("dependency-audit-profiles", "Retain dependency audit report", [
        "name: omd-python-dependency-audit-${{ matrix.profile }}", "path: |",
        "  audit-evidence-${{ matrix.profile }}/", "  !audit-evidence-${{ matrix.profile }}/*.tar.gz",
        "if-no-files-found: warn", "retention-days: 14",
    ]),
    ("pillow-source-builds", "Retain one canonical source archive", [
        "name: pillow-backport-canonical-source", "path: ${{ runner.temp }}/pillow-source/*.tar.gz",
        "if-no-files-found: warn", "retention-days: 30",
    ]),
])
def test_other_artifact_uploads_keep_their_existing_scope(job, name, inputs):
    body = _upload_step(job, name)
    assert body.split("        with:\n", 1)[1].strip() == "\n          ".join(inputs)


@pytest.mark.parametrize("runner,requested,system,cpu,macos,actual", [
    ("ubuntu-latest", "3.11", "Linux", "x86_64", "", "3.11"),
    ("ubuntu-latest", "3.12", "Linux", "x86_64", "", "3.12"),
    ("ubuntu-latest", "3.13", "Linux", "x86_64", "", "3.13"),
    ("macos-15", "3.11", "Darwin", "arm64", "15.8.3", "3.11"),
    ("macos-15", "3.13", "Darwin", "arm64", "15.8.3", "3.13"),
    ("macos-15", "3.12", "Darwin", "arm64", "15.8.3", "3.12"),
    ("macos-15-intel", "3.12", "Darwin", "x86_64", "15.8.3", "3.12"),
])
def test_source_build_target_probe_records_every_actual_target(tmp_path, runner, requested, system, cpu, macos, actual):
    result, proof = _run_source_target_probe(tmp_path, runner, requested, system, cpu, macos, actual)
    assert result.returncode == 0, result.stderr
    assert proof["declared_runner"] == runner
    assert proof["declared_python"] == requested
    assert proof["actual"]["system"] == system
    assert proof["actual"]["cpu"] == cpu
    assert proof["actual"]["macos_version"] == macos
    assert proof["actual"]["implementation"] == "CPython"
    assert proof["actual"]["python_version"] == actual + ".10"
    assert "abi" in proof["actual"]
    assert ("toolchain" in proof["expected"]) is (runner == "macos-15")
    assert ("toolchain" in proof["actual"]) is (runner == "macos-15")
    if system == "Linux":
        assert proof["actual"]["linux_release"] == {"ID": "probe-linux", "VERSION_ID": "42"}


@pytest.mark.parametrize("requested", ["3.11", "3.12", "3.13"])
@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize("change", [
    {"system": "Linux"}, {"cpu": "x86_64"}, {"macos": "26.2"},
    {"actual": "3.10"}, {"implementation": "PyPy"}, {"runner": "unreviewed-runner"},
])
def test_source_build_target_probe_rejects_mismatched_execution_even_optimized(tmp_path, requested, optimized, change):
    arguments = {"runner": "macos-15", "requested": requested, "system": "Darwin", "cpu": "arm64", "macos": "15.8.3", "actual": requested}
    arguments.update(change)
    result, proof = _run_source_target_probe(tmp_path, optimized=optimized, **arguments)
    assert result.returncode != 0
    assert proof["declared_runner"] == arguments["runner"]
    assert proof["actual"]["system"] == arguments["system"]
    assert proof["actual"]["cpu"] == arguments["cpu"]
    assert proof["actual"]["macos_version"] == arguments["macos"]


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize("runner,requested,macos", [
    ("xcode-27", "3.11", "27.0.1"), ("macos-26", "3.12", "26.2"),
])
def test_source_build_target_probe_rejects_retired_runner_after_retaining_evidence(tmp_path, optimized, runner, requested, macos):
    result, proof = _run_source_target_probe(
        tmp_path, runner, requested, "Darwin", "arm64", macos, requested,
        optimized=optimized,
    )
    assert result.returncode != 0
    assert proof["declared_runner"] == runner
    assert proof["expected"] is None
    assert proof["actual"]["macos_version"] == macos


@pytest.mark.parametrize("runner,requested,macos,developer,build", [
    ("macos-15", "3.11", "15.8.3", "/Applications/Xcode_16.4.app/Contents/Developer", "16F6"),
    ("macos-15", "3.12", "15.8.3", "/Applications/Xcode_16.4.app/Contents/Developer", "16F6"),
    ("macos-15", "3.13", "15.8.3", "/Applications/Xcode_16.4.app/Contents/Developer", "16F6"),
])
@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize("change", [
    {"developer_dir": "/Applications/Xcode_27.3_Release_Candidate.app/Contents/Developer"},
    {"xcode": {"returncode": 0, "stdout": "Xcode 27.3\nBuild version 27C47\n", "stderr": ""}},
    {"sdk_version": {"returncode": 0, "stdout": "27.3\n", "stderr": ""}},
    {"sdk_path": {"returncode": 0, "stdout": "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk\n", "stderr": ""}},
    {"clang_path": {"returncode": 0, "stdout": "/Library/Developer/CommandLineTools/usr/bin/clang\n", "stderr": ""}},
    {"xcode": {"returncode": 7, "stdout": "", "stderr": "toolchain missing\n"}},
    {"clang_version": {"returncode": 0, "stdout": "", "stderr": ""}},
])
def test_xcode_target_rejects_toolchain_mismatch_after_retaining_evidence(tmp_path, optimized, change, runner, requested, macos, developer, build):
    result, proof = _run_source_target_probe(
        tmp_path, runner, requested, "Darwin", "arm64", macos, requested,
        optimized=optimized, toolchain_change=change,
    )
    assert result.returncode != 0
    assert proof["expected"]["toolchain"]["xcode_build"] == build
    assert proof["actual"]["toolchain"]["developer_dir"] == change.get(
        "developer_dir", developer,
    )
    for command in ("xcode", "sdk_version", "sdk_path", "clang_path", "clang_version"):
        assert set(proof["actual"]["toolchain"][command]) == {"argv", "returncode", "stdout", "stderr"}
        if command in change:
            assert proof["actual"]["toolchain"][command]["returncode"] == change[command]["returncode"]
            assert proof["actual"]["toolchain"][command]["stdout"] == change[command]["stdout"]
            assert proof["actual"]["toolchain"][command]["stderr"] == change[command]["stderr"]


@pytest.mark.parametrize("runner,step_name,developer", [
    ("macos-15", "Select the reviewed stable macOS 15 Xcode", "/Applications/Xcode_16.4.app/Contents/Developer"),
])
def test_xcode_stable_selection_applies_to_every_later_build_step(runner, step_name, developer):
    job = _job("pillow-source-arm-bundle")
    assert f"runs-on: {runner}" in job
    selection = job.split(f"      - name: {step_name}\n", 1)[1].split("      - name:", 1)[0]
    assert f"DEVELOPER_DIR={developer}" in selection
    assert '>> "$GITHUB_ENV"' in selection
    assert job.index(step_name) < job.index("Verify the declared source-build target")
    assert "xcode-select" not in job
    assert "      - name: Select the reviewed stable Xcode\n" not in job
    configuration = (ROOT / ".github" / "actionlint.yaml").read_text()
    assert configuration == "self-hosted-runner:\n  labels: [xcode-27]\n"


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize("runner,requested,macos", [
    ("macos-15", "3.11", "15.8.3"), ("macos-15", "3.12", "15.8.3"),
    ("macos-15", "3.13", "15.8.3"),
])
def test_toolchain_missing_command_retains_all_five_records(tmp_path, optimized, runner, requested, macos):
    result, proof = _run_source_target_probe(
        tmp_path, runner, requested, "Darwin", "arm64", macos, requested,
        optimized=optimized, missing_command="xcode",
    )
    assert result.returncode != 0
    commands = proof["actual"]["toolchain"]
    assert commands["xcode"]["returncode"] is None
    assert commands["xcode"]["stdout"] == ""
    assert "probe tool absent" in commands["xcode"]["stderr"]
    assert all(commands[name]["returncode"] == 0 for name in ("sdk_version", "sdk_path", "clang_path", "clang_version"))


@pytest.mark.parametrize("requested", ["3.11", "3.12", "3.13"])
@pytest.mark.parametrize("optimized", [False, True])
def test_macos15_does_not_accept_the_xcode27_tuple(tmp_path, requested, optimized):
    change = {"xcode": {"returncode": 0, "stdout": "Xcode 27.1\nBuild version 27A9275\n", "stderr": ""}}
    result, proof = _run_source_target_probe(
        tmp_path, "macos-15", requested, "Darwin", "arm64", "15.8.3", requested,
        optimized=optimized, toolchain_change=change,
    )
    assert result.returncode != 0
    assert proof["expected"]["toolchain"]["xcode_build"] == "16F6"
    assert proof["actual"]["toolchain"]["xcode"]["stdout"] == change["xcode"]["stdout"]


def _run_source_target_probe(tmp_path, runner, requested, system, cpu, macos, actual, implementation="CPython", optimized=False, toolchain_change=None, missing_command=None):
    assert "scripts/pillow_source_case.sh target" in _job("pillow-source-builds")
    assert "scripts/pillow_source_case.sh target" in _job("pillow-source-arm-bundle")
    source = _case_namespace()["TARGET_PROBE"]
    developer = "/Applications/Xcode_16.4.app/Contents/Developer" if runner == "macos-15" else "/Applications/Xcode_27.1.app/Contents/Developer"
    xcode, build, sdk = ("16.4", "16F6", "15.5") if runner == "macos-15" else ("27.1", "27A9275", "27.0")
    toolchain = {
        "developer_dir": developer,
        "xcode": {"returncode": 0, "stdout": f"Xcode {xcode}\nBuild version {build}\n", "stderr": ""},
        "sdk_version": {"returncode": 0, "stdout": sdk + "\n", "stderr": ""},
        "sdk_path": {"returncode": 0, "stdout": f"{developer}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX{sdk}.sdk\n", "stderr": ""},
        "clang_path": {"returncode": 0, "stdout": f"{developer}/Toolchains/XcodeDefault.xctoolchain/usr/bin/clang\n", "stderr": ""},
        "clang_version": {"returncode": 0, "stdout": "Apple clang version 18.0.0\n", "stderr": ""},
    }
    toolchain.update(toolchain_change or {})
    prefix = f"""import platform, sys, subprocess
from types import SimpleNamespace
probe_commands = {{
    ('xcodebuild', '-version'): {toolchain['xcode']!r},
    ('xcrun', '--sdk', 'macosx', '--show-sdk-version'): {toolchain['sdk_version']!r},
    ('xcrun', '--sdk', 'macosx', '--show-sdk-path'): {toolchain['sdk_path']!r},
    ('xcrun', '--find', 'clang'): {toolchain['clang_path']!r},
    ('xcrun', 'clang', '--version'): {toolchain['clang_version']!r},
}}
def probe_run(argv, **kwargs):
    if {missing_command!r} == 'xcode' and argv == ['xcodebuild', '-version']:
        raise FileNotFoundError('probe tool absent')
    return SimpleNamespace(**probe_commands[tuple(argv)])
subprocess.run = probe_run
platform.system = lambda: {system!r}
platform.machine = lambda: {cpu!r}
platform.mac_ver = lambda: ({macos!r}, ('', '', ''), {cpu!r})
platform.platform = lambda: {system + '-' + macos + '-' + cpu!r}
platform.python_implementation = lambda: {implementation!r}
platform.python_version = lambda: {actual + '.10'!r}
platform.freedesktop_os_release = lambda: {{'ID': 'probe-linux', 'VERSION_ID': '42'}}
sys.version_info = {tuple(int(value) for value in actual.split('.')) + (10, 'final', 0)!r}
"""
    process = subprocess.run(
        [sys.executable, *(["-O"] if optimized else []), "-c", prefix + source],
        env={**os.environ, "DECLARED_RUNNER": runner, "DECLARED_PYTHON": requested, "DEVELOPER_DIR": toolchain["developer_dir"]},
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    proof_file = tmp_path / "pillow-build-evidence" / "execution-target.json"
    assert proof_file.is_file(), process.stderr
    return process, json.loads(proof_file.read_text())


@pytest.mark.parametrize("case", ["installed", "missing", "broken-library", "zlib-failure"])
def test_macos_build_prerequisites_reuse_installed_libraries_and_fail_closed(tmp_path, case):
    assert "scripts/pillow_source_case.sh prerequisites" in _job("pillow-source-builds")
    source = _case_namespace()["MAC_PREREQUISITES"]
    assert "HOMEBREW_NO_INSTALL_UPGRADE" in _case_namespace()["MAC_ENV"]
    prefixes = tmp_path / "prefixes"
    for formula, header, library in (("jpeg-turbo", "jpeglib.h", "libjpeg.dylib"), ("libtiff", "tiff.h", "libtiff.dylib")):
        prefix = prefixes / formula
        (prefix / "include").mkdir(parents=True)
        (prefix / "lib").mkdir()
        (prefix / "include" / header).touch()
        if not (case == "broken-library" and formula == "jpeg-turbo"):
            (prefix / "lib" / library).touch()
        if not (case == "missing" and formula == "jpeg-turbo"):
            (prefix / "installed").touch()
    brew = tmp_path / "brew"
    brew.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert all(os.environ.get(name) == '1' for name in ('HOMEBREW_NO_AUTO_UPDATE', 'HOMEBREW_NO_INSTALL_UPGRADE', 'HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK'))
args = sys.argv[1:]
with Path(os.environ['BREW_CALLS']).open('a') as stream:
    stream.write(json.dumps(args) + '\\n')
formula = args[-1]
assert formula in ('jpeg-turbo', 'libtiff'), args
prefix = Path(os.environ['BREW_PREFIXES']) / formula
if args[:2] == ['list', '--versions']:
    sys.exit(0 if (prefix / 'installed').exists() else 1)
elif args[0] == 'install':
    (prefix / 'installed').touch()
elif args[0] == '--prefix':
    print(prefix)
else:
    raise AssertionError(args)
""")
    brew.chmod(0o755)
    xcrun = tmp_path / "xcrun"
    xcrun.write_text("""#!/usr/bin/env python3
import os, sys
from pathlib import Path
args = sys.argv[1:]
assert args[0] == 'clang' and '-lz' in args
output = Path(args[args.index('-o') + 1])
output.write_text('#!/bin/sh\\nexit ' + ('1' if os.environ['PROBE_CASE'] == 'zlib-failure' else '0') + '\\n')
output.chmod(0o755)
""")
    xcrun.chmod(0o755)
    github_env = tmp_path / "github-env"
    calls = tmp_path / "brew-calls.jsonl"
    step_env = _case_namespace()["MAC_ENV"]
    process = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", source],
        env={**os.environ, **step_env, "PATH": f"{tmp_path}:{os.environ['PATH']}", "BREW_PREFIXES": str(prefixes), "BREW_CALLS": str(calls), "RUNNER_TEMP": str(tmp_path), "GITHUB_ENV": str(github_env), "PROBE_CASE": case},
        capture_output=True, text=True, check=False,
    )
    assert (process.returncode == 0) is (case in {"installed", "missing"}), process.stderr
    commands = [json.loads(line) for line in calls.read_text().splitlines()]
    assert [command for command in commands if command[0] == "install"] == ([["install", "jpeg-turbo"]] if case == "missing" else [])
    if process.returncode == 0:
        roots = dict(line.split("=", 1) for line in github_env.read_text().splitlines())
        assert roots == {"JPEG_ROOT": str(prefixes / "jpeg-turbo"), "TIFF_ROOT": str(prefixes / "libtiff")}


def test_arm_bundle_retains_three_explicit_independent_case_pipelines():
    bundle = _job("pillow-source-arm-bundle")
    assert "runs-on: macos-15" in bundle
    assert "timeout-minutes: 100" in bundle
    assert "continue-on-error" not in bundle
    for minor in ("3.11", "3.12", "3.13"):
        case = "arm" + minor.replace(".", "")
        assert f"id: {case}_python" in bundle
        assert f"python-version: \"{minor}\"" in bundle
        assert f"steps.{case}_python.outputs.python-path" in bundle
        assert f"name: pillow-backport-macos-15-py{minor}" in bundle
        assert f"path: ${{{{ steps.{case}_bootstrap.outputs.evidence_dir }}}}" in bundle
    assert bundle.count("update-environment: false") == 3
    assert bundle.count("architecture: arm64") == 3
    assert "Require all three isolated ARM cases" in bundle


def test_source_case_payload_has_one_shared_executable_implementation():
    script = ROOT / "scripts" / "pillow_source_case.sh"
    assert script.is_file()
    source = script.read_text()
    assert source.count("Official installed ImageMath regression failed") == 0
    assert "scripts/audit_pillow_backport.py" in source
    assert "packaging/pillow-backport/build_backport.py" in source
    for job in ("pillow-source-builds", "pillow-source-arm-bundle"):
        body = _job(job)
        assert "scripts/pillow_source_case.sh" in body
        assert "import platform" not in body
        assert "HOMEBREW_NO_INSTALL_UPGRADE" not in body


@pytest.mark.parametrize("case_index", range(3))
@pytest.mark.parametrize("stage_index", range(11))
@pytest.mark.parametrize("outcome", ["failure", "cancelled", "skipped", ""])
def test_bundle_gate_rejects_each_failed_or_missing_case_stage(case_index, stage_index, outcome):
    source = _job("pillow-source-arm-bundle").split("      - name: Require all three isolated ARM cases\n", 1)[1]
    shell = textwrap.dedent(source.split("        run: |\n", 1)[1])
    statuses = [["success"] * 11 for _ in range(3)]
    statuses[case_index][stage_index] = outcome
    env = {**os.environ, **{f"ARM{minor}_RESULTS": " ".join(values) for minor, values in zip((311, 312, 313), statuses, strict=True)}}
    process = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", shell], env=env, capture_output=True, text=True, check=False)
    assert process.returncode != 0


def test_bundle_gate_accepts_only_three_complete_successful_cases():
    bundle = _job("pillow-source-arm-bundle")
    source = bundle.split("      - name: Require all three isolated ARM cases\n", 1)[1]
    shell = textwrap.dedent(source.split("        run: |\n", 1)[1])
    env = {**os.environ, **{f"ARM{minor}_RESULTS": " ".join(["success"] * 11) for minor in (311, 312, 313)}}
    process = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", shell], env=env, capture_output=True, text=True, check=False)
    assert process.returncode == 0, process.stderr
    phases = _case_namespace()["PHASES"]
    for minor in (311, 312, 313):
        case = f"arm{minor}"
        previous = "python"
        for phase in phases:
            step = bundle.split(f"        id: {case}_{phase}\n", 1)[1].split("      - name:", 1)[0]
            condition = step.split("        if: ", 1)[1].splitlines()[0]
            # Explicit own-case predecessors keep later cases runnable after another case fails.
            assert condition == f"always() && steps.arm_checkout.outcome == 'success' && steps.arm_toolchain.outcome == 'success' && steps.{case}_{previous}.outcome == 'success'"
            previous = phase
        upload = bundle.split(f"        id: {case}_upload\n", 1)[1].split("      - name:", 1)[0]
        assert f"steps.{case}_bootstrap.outputs.case_root != ''" in upload
        assert f"steps.{case}_bootstrap.outputs.evidence_dir != ''" in upload
        assert f"path: ${{{{ steps.{case}_bootstrap.outputs.evidence_dir }}}}\n" in upload


def _private_case_fixture(tmp_path, monkeypatch):
    namespace = _case_namespace()
    runner_temp = tmp_path.resolve()
    root = runner_temp / "case"
    work, scratch, venv = root / "work", root / "tmp", root / "venv"
    evidence, cache = work / "pillow-build-evidence", scratch / "cache"
    source, repeat = scratch / "pillow-source", scratch / "pillow-source-repeat"
    site = venv / "lib/python3.11/site-packages"
    for path in (evidence, cache, source, repeat, site / "PIL", venv / "bin"):
        path.mkdir(parents=True, exist_ok=True)
    executable = venv / "bin/python"
    executable.symlink_to(Path(sys.executable).resolve())
    monkeypatch.setenv("RUNNER_TEMP", str(runner_temp))
    archive, repeated = source / namespace["ARCHIVE"], repeat / namespace["ARCHIVE"]
    archive.write_bytes(b"same canonical reviewed source")
    repeated.write_bytes(archive.read_bytes())
    identity = {"source_url": archive.as_uri(), "wheel_path": str(cache / "pillow.whl")}
    proof = {"platform": {"executable": str(executable)}, "wheel_identity": identity, "modules": {}}
    for name in ("PIL", "PIL.ImageMath", "PIL._imaging", "PIL._imagingmath"):
        path = site / "PIL" / (name + ".so")
        path.write_bytes(b"fixture package payload")
        proof["modules"][name] = {"path": str(path)}
    state = {
        "mode": "bundled-arm", "case_id": "macos-15-py3.11", "phases": ["bootstrap"],
        "paths": {"runner_temp": str(runner_temp), "checkout_root": str(ROOT), "case_root": str(root), "venv_root": str(venv), "work_root": str(work), "temporary_root": str(scratch), "evidence_root": str(evidence), "cache_root": str(cache), "source_root": str(source), "repeat_root": str(repeat)},
        "interpreter": {"setup_prefix": sys.base_prefix, "prefix": str(venv), "base_prefix": sys.base_prefix, "executable": str(executable), "site_packages": [str(site)], "config": {"include-system-site-packages": "false"}},
        "source": {"archive": str(archive), "repeat_archive": str(repeated), "archive_sha256": namespace["digest"](archive), "repeat_archive_sha256": namespace["digest"](repeated), "comparison_exit_code": 0},
        "commands": [{"label": "verify-installed", "cwd": str(work), "command": [str(executable)]}],
        "_phase": "target", "_deadline_monotonic": time.monotonic() + 10, "_base_path": os.environ["PATH"],
    }
    namespace["write_json"](evidence / "installed-artifact-proof.json", proof)
    namespace["write_json"](evidence / "wheel-identity.json", identity)
    (evidence / "retained-wheel").mkdir()
    namespace["write_json"](evidence / "retained-wheel/origin.json", {"url": archive.as_uri()})
    for name in ("official-imagemath", "normal-codecs", "pip-check"):
        command = [str(executable), "-m", "pip", "check"] if name == "pip-check" else [str(executable), "-I"]
        if name == "official-imagemath":
            command.extend([str(evidence / "test_official_imagemath.py"), "--junitxml=" + str(evidence / "official-imagemath.xml")])
        namespace["write_json"](evidence / (name + ".command.json"), {"command": command, "cwd": None if name == "pip-check" else str(evidence), "exit_code": 0})
    return namespace, state


def test_case_boundary_accepts_interpreter_symlink_same_source_bytes_and_null_pip_cwd(tmp_path, monkeypatch):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    assert not Path(state["interpreter"]["executable"]).resolve().is_relative_to(Path(state["paths"]["venv_root"]))
    namespace["validate_case_proofs"](state)


@pytest.mark.parametrize("change", ["cache", "source", "repeat", "evidence", "venv", "module", "executable", "runtime-command", "runtime-cwd", "source-url", "wheel-path", "inherited-site", "runner-temp", "missing-root"])
@pytest.mark.parametrize("optimized", [False, True])
def test_case_boundary_rejects_real_cross_case_paths(tmp_path, monkeypatch, change, optimized):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    sibling = tmp_path / "other-case"
    sibling.mkdir()
    evidence = Path(state["paths"]["evidence_root"])
    if change in {"cache", "source", "repeat", "evidence", "venv"}:
        state["paths"][change + "_root"] = str(sibling)
    elif change == "module":
        outside = sibling / "outside.so"
        outside.write_bytes(b"another case's payload")
        proof = namespace["read_json"](evidence / "installed-artifact-proof.json")
        proof["modules"]["PIL"]["path"] = str(outside)
        namespace["write_json"](evidence / "installed-artifact-proof.json", proof)
    elif change == "executable":
        state["interpreter"]["executable"] = str(sibling / "bin/python")
    elif change in {"runtime-command", "runtime-cwd"}:
        path = evidence / "normal-codecs.command.json"
        command = namespace["read_json"](path)
        if change == "runtime-command":
            command["command"][0] = str(sibling / "python")
        else:
            command["cwd"] = str(sibling)
        namespace["write_json"](path, command)
    elif change in {"source-url", "wheel-path"}:
        identity = namespace["read_json"](evidence / "wheel-identity.json")
        identity["source_url" if change == "source-url" else "wheel_path"] = (sibling / "archive.tar.gz").as_uri() if change == "source-url" else str(sibling / "wheel.whl")
        namespace["write_json"](evidence / "wheel-identity.json", identity)
        proof = namespace["read_json"](evidence / "installed-artifact-proof.json")
        proof["wheel_identity"] = identity
        namespace["write_json"](evidence / "installed-artifact-proof.json", proof)
    elif change == "inherited-site":
        state["interpreter"]["config"]["include-system-site-packages"] = "true"
    elif change == "runner-temp":
        state["paths"]["runner_temp"] = str(tmp_path.parent)
    else:
        del state["paths"]["cache_root"]
    # Run the production validator with optimization too; no assert controls acceptance.
    runner = "\nstate=json.loads(Path(sys.argv[1]).read_text())\ntry:\n validate_case_proofs(state)\nexcept (CaseFailure,KeyError):\n sys.exit(17)\nraise SystemExit(0)\n"
    fixture = tmp_path / "boundary-fixture.json"
    fixture.write_text(json.dumps(state))
    process = subprocess.run([sys.executable, *(["-O"] if optimized else []), "-c", "__name__='pillow_source_case_contract'\n" + _case_source() + runner, str(fixture)], env=os.environ, capture_output=True, text=True, check=False)
    assert process.returncode == 17, process.stderr


@pytest.mark.parametrize("phases,requested,failed", [([], "target", False), (["bootstrap"], "install", False), (["bootstrap", "target"], "target", False), (["bootstrap", "cache"], "prerequisites", False), (["bootstrap"], "target", True)])
def test_case_phase_order_and_failure_cannot_be_reset(phases, requested, failed):
    namespace = _case_namespace()
    state = {"phases": phases, "failed_phase": "target" if failed else None}
    with pytest.raises(namespace["CaseFailure"]):
        namespace["check_phase"](state, requested)


def test_absolute_case_python_ignores_poisoned_path_and_environment(tmp_path, monkeypatch):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    poison = tmp_path / "poison"
    poison.mkdir()
    (poison / "python").write_text("#!/bin/sh\nexit 99\n")
    (poison / "python").chmod(0o755)
    monkeypatch.setenv("PATH", str(poison) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PYTHONPATH", str(poison))
    monkeypatch.setenv("PYTHONHOME", str(poison))
    monkeypatch.setenv("PIP_NO_CACHE_DIR", "1")
    env = namespace["command_environment"](state)
    assert env["PATH"].split(os.pathsep)[0] == str(Path(state["paths"]["venv_root"]) / "bin")
    assert env["PYTHONNOUSERSITE"] == "1"
    assert not {"PYTHONPATH", "PYTHONHOME", "PIP_NO_CACHE_DIR"} & env.keys()
    assert env["TMPDIR"] == state["paths"]["temporary_root"]
    output = namespace["run_command"](state, "absolute-python-fixture", [sys.executable, "-I", "-c", "print('selected absolute interpreter')"])
    assert output.strip() == "selected absolute interpreter"


def test_case_deadline_kills_its_actual_descendant_group_and_retains_failure(tmp_path, monkeypatch):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    state["commands"] = []
    state["_deadline_monotonic"] = time.monotonic() + 2
    child_pid = tmp_path / "child.pid"
    code = "import pathlib,signal,subprocess,sys,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); p=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)']); pathlib.Path(sys.argv[1]).write_text(str(p.pid)); print('before timeout',flush=True); time.sleep(60)"
    started = time.monotonic()
    with pytest.raises(namespace["CaseFailure"]) as failure:
        namespace["run_command"](state, "timeout-fixture", [sys.executable, "-I", "-c", code, str(child_pid)])
    assert failure.value.exit_code == 124
    assert time.monotonic() - started < 9
    record = state["commands"][-1]
    assert record["timed_out"] and record["exit_code"] == 124
    assert "before timeout" in (Path(state["paths"]["evidence_root"]) / record["stdout"]).read_text()
    assert not (Path(state["paths"]["evidence_root"]) / "case-boundary.json").exists()
    status = subprocess.run(["ps", "-p", child_pid.read_text(), "-o", "stat="], capture_output=True, text=True, check=False)
    assert status.returncode != 0 or not status.stdout.strip() or status.stdout.strip().startswith("Z")
    count = len(state["commands"])
    with pytest.raises(namespace["CaseFailure"]):
        namespace["run_command"](state, "expired-deadline", [sys.executable, "-c", "raise SystemExit(99)"])
    assert len(state["commands"]) == count + 1
    assert state["commands"][-1]["exit_code"] == 124


def test_case_paths_reject_real_alias_and_overlapping_private_roots(tmp_path, monkeypatch):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    alias = Path(state["paths"]["case_root"]) / "alias"
    alias.symlink_to(state["paths"]["cache_root"], target_is_directory=True)
    changed = copy.deepcopy(state)
    changed["paths"]["cache_root"] = str(alias)
    with pytest.raises(namespace["CaseFailure"]):
        namespace["validate_case_paths"](changed)
    changed = copy.deepcopy(state)
    changed["paths"]["cache_root"] = state["paths"]["source_root"]
    with pytest.raises(namespace["CaseFailure"]):
        namespace["validate_case_paths"](changed)


def test_real_bootstrap_uses_its_selected_base_and_records_actual_venv(tmp_path):
    script = ROOT / "scripts/pillow_source_case.sh"
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"head": {"sha": "e" * 40}}}))
    output = tmp_path / "outputs"
    output.touch()
    env = {**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_WORKSPACE": str(ROOT), "GITHUB_OUTPUT": str(output), "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2", "GITHUB_EVENT_PATH": str(event), "GITHUB_EVENT_NAME": "pull_request", "GITHUB_SHA": "f" * 40}
    minor = f"{sys.version_info.major}.{sys.version_info.minor}"
    base = str(Path(sys._base_executable).resolve())
    process = subprocess.run([str(script), "bootstrap", "macos-15", minor, base], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    if minor not in {"3.11", "3.12", "3.13"}:
        assert process.returncode != 0 and "Unreviewed source case" in process.stderr
        return
    assert process.returncode == 0, process.stderr
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    state = json.loads((Path(outputs["case_root"]) / "state.json").read_text())
    assert state["phases"] == ["bootstrap"]
    assert state["interpreter"]["prefix"] == state["paths"]["venv_root"]
    assert state["interpreter"]["config"]["include-system-site-packages"] == "false"
    assert state["run"]["workflow_event_head"] == "e" * 40
    assert state["run"]["github_sha"] == "f" * 40
    assert state["run"]["checkout_sha"] not in {"e" * 40, "f" * 40}
    assert state["deadline"]["budget_seconds"] == 1500
    state_file = Path(outputs["case_root"]) / "state.json"
    original = state_file.read_bytes()
    alias = tmp_path / "base-alias"
    alias.symlink_to(base)
    invalid = [
        (["target", "macos-15", "3.99", base, outputs["case_root"]], env),
        (["target", "macos-15", minor, str(alias), outputs["case_root"]], env),
        (["target", "macos-15", minor, base, ""], env),
        (["target", "macos-15", minor, base, outputs["case_root"]], {**env, "GITHUB_RUN_ID": "999"}),
        (["target", "macos-15", minor, base, outputs["case_root"]], {**env, "GITHUB_RUN_ATTEMPT": "9"}),
        (["target", "macos-15", minor, base, outputs["case_root"]], {**env, "RUNNER_TEMP": str(tmp_path.parent)}),
    ]
    for arguments, changed_env in invalid:
        rejected = subprocess.run([str(script), *arguments], cwd=ROOT, env=changed_env, capture_output=True, text=True, check=False)
        assert rejected.returncode != 0
        assert state_file.read_bytes() == original, "Rejecting another case must not mutate it"
    # A missing or out-of-order phase is rejected by the actual entry point.
    skipped = subprocess.run([str(script), "cache", "macos-15", minor, base, outputs["case_root"]], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert skipped.returncode != 0 and "phase was skipped" in skipped.stderr
    assert not (Path(outputs["evidence_dir"]) / "case-boundary.json").exists()


@pytest.mark.parametrize("exit_code", [0, 1, 17, 124])
def test_source_case_command_failure_keeps_its_actual_exit_and_raw_output(tmp_path, monkeypatch, exit_code):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    state["commands"] = []
    command = [sys.executable, "-I", "-c", f"print('raw command evidence',flush=True); raise SystemExit({exit_code})"]
    if exit_code:
        with pytest.raises(namespace["CaseFailure"]) as failure:
            namespace["run_command"](state, "exit-fixture", command)
        assert failure.value.exit_code == exit_code
    else:
        assert namespace["run_command"](state, "exit-fixture", command).strip() == "raw command evidence"
    record = state["commands"][-1]
    assert record["exit_code"] == exit_code and record["timed_out"] is False
    assert "raw command evidence" in (Path(state["paths"]["evidence_root"]) / record["stdout"]).read_text()


@pytest.mark.parametrize("change", [None, "event-head", "github-sha", "checkout-sha", "checkout-tree", "checkout-root"])
def test_each_phase_rechecks_actual_event_and_checkout_identity(tmp_path, monkeypatch, change):
    namespace, state = _private_case_fixture(tmp_path, monkeypatch)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"head": {"sha": "e" * 40}}}))
    for name, value in {"GITHUB_EVENT_PATH": str(event), "GITHUB_EVENT_NAME": "pull_request", "GITHUB_SHA": "f" * 40, "GITHUB_WORKSPACE": str(ROOT)}.items():
        monkeypatch.setenv(name, value)
    state["repo"] = str(ROOT)
    state["run"] = {"event_name": "pull_request", "workflow_event_head": "e" * 40, "github_sha": "f" * 40}
    for key, expression in (("checkout_sha", "HEAD"), ("checkout_tree", "HEAD^{tree}")):
        state["run"][key] = subprocess.run(["git", "rev-parse", expression], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    if change == "event-head":
        event.write_text(json.dumps({"pull_request": {"head": {"sha": "0" * 40}}}))
    elif change == "github-sha":
        monkeypatch.setenv("GITHUB_SHA", "0" * 40)
    elif change in {"checkout-sha", "checkout-tree"}:
        state["run"][change.replace("-", "_")] = "0" * 40
    elif change == "checkout-root":
        state["paths"]["checkout_root"] = str(tmp_path)
    if change:
        with pytest.raises(namespace["CaseFailure"]):
            namespace["validate_identity"](state)
    else:
        namespace["validate_identity"](state)
        assert [record["label"] for record in state["commands"][-2:]] == ["checkout-sha-check", "checkout-tree-check"]
        assert all(record["cwd"] == str(ROOT) for record in state["commands"][-2:])
