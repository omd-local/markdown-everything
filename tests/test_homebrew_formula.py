import importlib.metadata
import json
import re
import sys
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
FORMULA = ROOT / "packaging" / "homebrew" / "omd.rb"
MANIFEST = json.loads(
    (ROOT / "packaging/pillow-backport/manifest.json").read_text(encoding="utf-8")
)


def test_homebrew_formula_resolves_only_core_document_dependencies():
    formula = FORMULA.read_text(encoding="utf-8")

    assert '"#{buildpath}[ui]"' not in formula
    assert '"markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2"' in formula
    runtime_packages = re.search(r"runtime_packages = \[(.*?)\n    \]", formula, re.DOTALL)
    assert runtime_packages is not None
    pillow_requirement = re.search(
        r'"(pillow @ [^"\n]+)"\s*\\\s*"([^"\n]+)"\s*\\\s*"([^"\n]+)"',
        runtime_packages.group(1),
    )
    assert pillow_requirement is not None
    archive = MANIFEST["archive"]
    assert "".join(pillow_requirement.groups()) == (
        f"pillow @ {archive['url']}#sha256={archive['sha256']}"
    )
    assert '"--python=#{venv.root}/bin/python"' in formula
    assert '"install", "--no-compile", *runtime_packages' in formula
    assert '"#{buildpath}[all]"' not in formula
    assert 'runtime_packages << "mlx-whisper"' not in formula
    assert 'venv.pip_install "#{buildpath}[ui]"' not in formula
    assert 'venv.pip_install ["markitdown[all]>=0.1.6,<0.2"' not in formula


def test_homebrew_formula_preserves_extension_wheel_rpaths():
    formula = FORMULA.read_text(encoding="utf-8")

    assert re.search(r"^\s+preserve_rpath$", formula, re.MULTILINE)


def test_homebrew_cleanup_retains_only_the_reviewed_pillow_proof_inputs():
    formula = FORMULA.read_text(encoding="utf-8")
    declarations = re.findall(r"^  skip_clean (.*?)(?=\n\s*\n)", formula, re.MULTILINE | re.DOTALL)
    assert len(declarations) == 1
    retained = re.findall(r'"([^"\n]+)"', declarations[0])
    metadata = f"libexec/lib/python3.12/site-packages/pillow-{MANIFEST['version']}.dist-info"
    assert retained == [f"{metadata}/direct_url.json", f"{metadata}/RECORD"]


def test_homebrew_formula_checks_ui_is_deferred_without_gradio():
    formula = FORMULA.read_text(encoding="utf-8")

    assert "importlib.util.find_spec('gradio') is None" in formula
    assert 'shell_output("#{bin}/omd-ui --help")' in formula
    assert 'shell_output("#{bin}/omd-ui 2>&1", 2)' in formula
    assert "from omd.ui import build_app" not in formula
    assert 'if (bin/"omd-ui").exist?' not in formula


@pytest.mark.parametrize(
    "mismatch",
    [None, "decoded-url", "metadata-version", "runtime-version", "compiled-version",
     "missing-imagingmath", "source-url", "source-hash"],
)
def test_homebrew_installed_pillow_check_rejects_unreviewed_identity(monkeypatch, mismatch):
    """Exercise the recipe's installed-runtime check, including its failure paths."""
    formula = FORMULA.read_text(encoding="utf-8")
    block = re.search(
        r'system libexec/"bin/python", "-c", <<~PY\n(.*?)^    PY$',
        formula,
        re.DOTALL | re.MULTILINE,
    )
    assert block is not None
    archive = MANIFEST["archive"]
    origin = {"url": archive["url"], "archive_info": {"hashes": {"sha256": archive["sha256"]}}}
    pillow = ModuleType("PIL")
    pillow.__version__ = MANIFEST["version"]
    pillow._imaging = SimpleNamespace(PILLOW_VERSION=MANIFEST["version"])
    pillow._imagingmath = SimpleNamespace(__file__="/installed/PIL/_imagingmath.so")
    distribution = SimpleNamespace(
        version=MANIFEST["version"],
        read_text=lambda filename: json.dumps(origin) if filename == "direct_url.json" else None,
    )
    if mismatch == "decoded-url":
        origin["url"] = unquote(origin["url"])
    elif mismatch == "metadata-version":
        distribution.version = MANIFEST["base_version"]
    elif mismatch == "runtime-version":
        pillow.__version__ = MANIFEST["base_version"]
    elif mismatch == "compiled-version":
        pillow._imaging.PILLOW_VERSION = MANIFEST["base_version"]
    elif mismatch == "missing-imagingmath":
        pillow._imagingmath.__file__ = None
    elif mismatch == "source-url":
        origin["url"] = "https://example.com/unreviewed-pillow.tar.gz"
    elif mismatch == "source-hash":
        origin["archive_info"]["hashes"]["sha256"] = "0" * 64
    monkeypatch.setitem(sys.modules, "PIL", pillow)
    monkeypatch.setattr(importlib.metadata, "distribution", lambda name: distribution)
    check = compile(textwrap.dedent(block.group(1)), str(FORMULA), "exec")
    if mismatch in (None, "decoded-url"):
        exec(check, {})  # noqa: S102 - execute the checked-in formula's runtime check
    else:
        with pytest.raises(AssertionError):
            exec(check, {})  # noqa: S102 - execute the checked-in formula's runtime check


def test_homebrew_formula_checks_home_contract_and_persistent_build_identity():
    formula = FORMULA.read_text(encoding="utf-8")

    assert "env -u OMD_BUILD_REVISION #{bin}/omd capabilities --json" in formula
    assert 'assert_equal version.to_s, capabilities.fetch("package_version")' in formula
    assert 'assert_equal 1, capabilities.fetch("protocol_version")' in formula
    assert 'capabilities.fetch("enrich_note").fetch("supported")' in formula
    assert 'assert_equal [1], capabilities.fetch("enrich_note").fetch("schema_versions")' in formula
    assert r'assert_match(/\A[0-9a-f]{40}\z/, capabilities.fetch("build_revision"))' in formula
    assert 'disclosure = capabilities.fetch("hosted_ai_disclosure")' in formula
    assert 'assert_equal 1, disclosure.fetch("schema_version")' in formula


def test_homebrew_formula_closes_mcp_stdin_without_shell_redirection():
    formula = FORMULA.read_text(encoding="utf-8")

    assert 'pipe_output(bin/"omd-mcp", "", 0)' in formula
    assert 'shell_output("#{bin}/omd-mcp < /dev/null")' not in formula


def test_homebrew_formula_converts_pdf_and_asserts_extracted_text():
    formula = FORMULA.read_text(encoding="utf-8")

    assert '(testpath/"hi.pdf").binwrite(pdf)' in formula
    assert 'system bin/"omd", testpath/"hi.pdf", "-o", testpath/"pdf.md"' in formula
    assert 'assert_match "OMD PDF smoke", (testpath/"pdf.md").read' in formula


def test_homebrew_formula_uses_organisation_repository_urls():
    formula = FORMULA.read_text(encoding="utf-8")
    owners = re.findall(
        r"github\.com/([^/\s\"']+)/markdown-everything",
        formula,
    )

    assert owners
    assert set(owners) == {"omd-local"}


def test_homebrew_formula_pins_current_public_release_asset():
    formula = FORMULA.read_text(encoding="utf-8")

    assert 'version "0.3.0b3"' not in formula
    assert (
        'url "https://github.com/omd-local/markdown-everything/releases/'
        'download/v0.3.0b7/omd-0.3.0b7.tar.gz"'
    ) in formula
    checksum = re.search(r'^\s*sha256 "([0-9a-f]{64})"$', formula, re.MULTILINE)
    assert checksum
    assert checksum.group(1) == "5d9c16379fc1acbdc44655e35bdecb57422eac1522de7312d0043f8399291301"
    assert "archive/refs/tags/v0.2.0.tar.gz" not in formula
