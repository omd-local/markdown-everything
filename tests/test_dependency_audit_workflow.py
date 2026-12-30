"""Keep dependency auditing active for routine security checks and wheel builds."""

import json
import os
import re
import subprocess
import sys
import textwrap
from itertools import product
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _job(name):
    workflow = WORKFLOW.read_text()
    match = re.search(
        rf"^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
        workflow,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"Missing {name} job"
    return match.group("body")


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
    assert "needs: [dependency-audit-profiles, pillow-source-builds]" in aggregate
    assert "if: always()" in aggregate
    assert "continue-on-error" not in aggregate
    assert "contents: write" not in aggregate
    assert "needs['dependency-audit-profiles'].result" in aggregate
    assert "needs['pillow-source-builds'].result" in aggregate


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
@pytest.mark.parametrize("build_result", ["success", "failure", "cancelled", "skipped", ""])
def test_required_dependency_audit_check_rejects_any_unsuccessful_profile(result, build_result):
    aggregate = _job("dependency-audit")
    step_name = "      - name: Require all dependency audit profiles\n"
    assert step_name in aggregate
    source = aggregate.split(step_name, 1)[1].split("        run: |\n", 1)[1]
    process = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", textwrap.dedent(source)],
        env={**os.environ, "AUDIT_RESULT": result, "PILLOW_BUILD_RESULT": build_result},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (process.returncode == 0) is (result == build_result == "success")
    if result != "success":
        assert "Dependency audit profiles did not all pass" in process.stderr
    elif build_result != "success":
        assert "Patched Pillow source builds did not all pass" in process.stderr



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
    assert targets == {
        ("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.12"), ("ubuntu-latest", "3.13"),
        ("macos-15", "3.11"), ("macos-15", "3.12"), ("macos-15", "3.13"),
        ("macos-15-intel", "3.12"),
    }
    assert "fail-fast: false" in job
    assert "Select a fresh private wheel cache" in job
    assert "cmp " in job
    assert "pip install --no-deps" in job
    assert "--freeze-wheel --verify-only --source-archive" in job
    assert "python scripts/audit_pillow_backport.py --verify-only --source-archive" in job
    assert "continue-on-error" not in job
    assert "if: always()" in job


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
    job = _job("pillow-source-builds")
    selection = job.split(f"      - name: {step_name}\n", 1)[1].split("      - name:", 1)[0]
    assert f"if: matrix.os == '{runner}'" in selection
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
    job = _job("pillow-source-builds")
    step_name = "      - name: Verify the declared source-build target\n"
    assert step_name in job
    step = job.split(step_name, 1)[1].split("      - name:", 1)[0]
    assert 'DECLARED_RUNNER: ${{ matrix.os }}' in step
    assert 'DECLARED_PYTHON: ${{ matrix.python-version }}' in step
    source = textwrap.dedent(step.split("        run: |\n", 1)[1])
    assert source.startswith("python - <<'PY'\n") and source.endswith("PY\n")
    source = source.removeprefix("python - <<'PY'\n").removesuffix("PY\n")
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
    job = _job("pillow-source-builds")
    step = job.split("      - name: Install macOS image build prerequisites\n", 1)[1].split("      - name:", 1)[0]
    assert "HOMEBREW_NO_INSTALL_UPGRADE" in step
    source = textwrap.dedent(step.split("        run: |\n", 1)[1])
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
    step_env = dict(re.findall(r'^          ([A-Z_]+): "([^"]*)"$', step, re.MULTILINE))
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
