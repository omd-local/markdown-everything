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
    assert "github.event_name != 'schedule'" in _job("test")
    assert "github.event_name != 'schedule'" in _job("wheel")


def test_audit_profiles_cover_homebrew_and_all_declared_conversion_extras():
    audit = _job("dependency-audit")
    assert "fail-fast: false" in audit
    assert "profile: [homebrew, all]" in audit
    assert "matrix.profile == 'homebrew'" in audit
    assert '".[audit]" "markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2"' in audit
    assert '"pillow>=13.0.0,<14"' in audit
    assert "matrix.profile == 'all'" in audit
    assert '".[all,audit]"' in audit
    assert 'find_spec("gradio") is None' in audit


def test_audit_findings_and_incomplete_coverage_cannot_be_silently_accepted():
    audit = _job("dependency-audit")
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
    audit = _job("dependency-audit")
    assert "permissions:\n  contents: read" in workflow
    assert "persist-credentials: false" in audit
    assert "if: always()" in audit
    assert "uses: actions/upload-artifact@v4" in audit
    assert "dependency-audit-${{ matrix.profile }}.json" in audit
    assert "if-no-files-found: warn" in audit
    assert "retention-days: 14" in audit


def test_wheel_build_stays_blocked_until_every_audit_profile_passes():
    wheel = _job("wheel")
    assert "needs: [disclosure-review, test, dependency-audit]" in wheel


def _validate_report(tmp_path, dependencies, profile="homebrew"):
    audit = _job("dependency-audit")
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
    return [{"name": name, "version": "13.0.0", "vulns": []} for name in names]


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
