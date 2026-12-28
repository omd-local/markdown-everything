"""Keep dependency auditing active for routine security checks and wheel builds."""

from pathlib import Path
import json
import os
import re
import subprocess
import sys
import textwrap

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
    assert '".[audit]" "markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2"' in audit
    assert '"pillow>=13.1.0,<14"' in audit
    assert "matrix.profile == 'all'" in audit
    assert '".[all,audit]"' in audit
    assert 'find_spec("gradio") is None' in audit


def test_audit_findings_and_incomplete_coverage_cannot_be_silently_accepted():
    audit = _job("dependency-audit-profiles")
    assert "python -m pip check" in audit
    assert "python -m pip_audit --local --skip-editable" in audit
    assert "--format json" in audit
    assert "--output" in audit
    assert "skip_reason" in audit
    assert "continue-on-error" not in audit
    assert "|| true" not in audit
    assert "--ignore-vuln" not in audit
    assert "sys.exit(1)" in audit


def test_audit_reports_are_retained_without_granting_write_credentials():
    workflow = WORKFLOW.read_text()
    audit = _job("dependency-audit-profiles")
    assert "permissions:\n  contents: read" in workflow
    assert "persist-credentials: false" in audit
    assert "if: always()" in audit
    assert "uses: actions/upload-artifact@v4" in audit
    assert "dependency-audit-${{ matrix.profile }}.json" in audit
    assert "if-no-files-found: warn" in audit
    assert "retention-days: 14" in audit


def test_wheel_build_stays_blocked_until_every_audit_profile_passes():
    wheel = _job("wheel")
    assert "needs: [disclosure-review, test, dependency-audit, test-pillow]" in wheel


def test_pillow_tests_require_audited_dependencies_and_real_image_support():
    job = _job("test-pillow")
    assert "needs: dependency-audit" in job
    assert 'python-version: ["3.11", "3.12", "3.13"]' in job
    assert '"pillow>=13.1.0,<14"' in job
    assert "from PIL import Image" in job
    assert "python -m pytest -q" in job
    assert "continue-on-error" not in job


def test_required_dependency_audit_check_keeps_a_stable_name():
    aggregate = _job("dependency-audit")
    assert "strategy:" not in aggregate
    assert "matrix:" not in aggregate
    assert "name:" not in aggregate.split("    steps:", 1)[0]
    assert "needs: [dependency-audit-profiles]" in aggregate
    assert "if: always()" in aggregate
    assert "continue-on-error" not in aggregate
    assert "contents: write" not in aggregate
    assert "needs['dependency-audit-profiles'].result" in aggregate


@pytest.mark.parametrize("result,expected_success", [
    ("success", True),
    ("failure", False),
    ("cancelled", False),
    ("skipped", False),
    ("", False),
])
def test_required_dependency_audit_check_rejects_any_unsuccessful_profile(result, expected_success):
    aggregate = _job("dependency-audit")
    step_name = "      - name: Require all dependency audit profiles\n"
    assert step_name in aggregate
    source = aggregate.split(step_name, 1)[1].split("        run: |\n", 1)[1]
    process = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", textwrap.dedent(source)],
        env={**os.environ, "AUDIT_RESULT": result},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (process.returncode == 0) is expected_success
    if not expected_success:
        assert "Dependency audit profiles did not all pass" in process.stderr


def _validate_report(tmp_path, dependencies, profile="homebrew"):
    audit = _job("dependency-audit-profiles")
    step = audit.split("      - name: Reject incomplete audit coverage\n", 1)[1]
    source = step.split("          python - <<'PY'\n", 1)[1].split("          PY\n", 1)[0]
    report = tmp_path / f"dependency-audit-{profile}.json"
    report.write_text(json.dumps({"dependencies": dependencies, "fixes": []}))
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(source)],
        cwd=tmp_path,
        env={**os.environ, "AUDIT_PROFILE": profile},
        capture_output=True,
        text=True,
        check=False,
    )


def _audited(*names):
    return [{"name": name, "version": "13.1.0", "vulns": []} for name in names]


def test_coverage_check_accepts_only_the_deliberate_first_party_skip(tmp_path):
    dependencies = _audited("markitdown", "pillow") + [
        {"name": "omd", "skip_reason": "distribution marked as editable"}
    ]
    result = _validate_report(tmp_path, dependencies)
    assert result.returncode == 0, result.stderr
    assert "Audited 2 Python dependencies" in result.stdout


@pytest.mark.parametrize("skipped", [
    {"name": "unpublished-parser", "skip_reason": "not found on PyPI"},
    {"name": "other-editable", "skip_reason": "distribution marked as editable"},
    {"name": "omd", "skip_reason": "not found on PyPI"},
])
def test_coverage_check_rejects_unexpected_skips(tmp_path, skipped):
    result = _validate_report(tmp_path, _audited("markitdown", "pillow") + [skipped])
    assert result.returncode != 0
    assert "Dependencies could not be audited" in result.stderr


@pytest.mark.parametrize("dependencies,profile", [
    ([], "homebrew"),
    (_audited("markitdown"), "homebrew"),
    (_audited("markitdown", "pillow"), "all"),
])
def test_coverage_check_rejects_empty_or_incomplete_profiles(tmp_path, dependencies, profile):
    result = _validate_report(tmp_path, dependencies, profile)
    assert result.returncode != 0


def test_all_profile_requires_the_video_downloader_in_the_audit(tmp_path):
    result = _validate_report(tmp_path, _audited("markitdown", "pillow", "yt-dlp"), "all")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("profile", ["homebrew", "all"])
@pytest.mark.parametrize("version", ["12.3.0", "13.0.0", "13.1.0rc1", "13.2.0rc1", "14.0.0"])
def test_coverage_rejects_out_of_policy_pillow_even_without_findings(tmp_path, profile, version):
    dependencies = _audited("markitdown", "pillow", "yt-dlp")
    dependencies[1]["version"] = version
    result = _validate_report(tmp_path, dependencies, profile)
    assert result.returncode != 0
    assert "Unsupported Pillow version" in result.stderr
