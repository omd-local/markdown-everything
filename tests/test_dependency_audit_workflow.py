"""Keep dependency auditing active for routine security checks and wheel builds."""

import os
import re
import subprocess
import textwrap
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
    assert "os: [ubuntu-latest, macos-15]" in job
    assert 'python-version: ["3.11", "3.12", "3.13"]' in job
    assert "os: macos-15-intel" in job
    assert "fail-fast: false" in job
    assert "Select a fresh private wheel cache" in job
    assert "cmp " in job
    assert "pip install --no-deps" in job
    assert "--freeze-wheel --verify-only --source-archive" in job
    assert "python scripts/audit_pillow_backport.py --verify-only --source-archive" in job
    assert "continue-on-error" not in job
    assert "if: always()" in job
