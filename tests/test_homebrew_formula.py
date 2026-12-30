import hashlib
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
import textwrap
import venv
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


def test_homebrew_virtualenv_excludes_system_packages(tmp_path):
    formula = FORMULA.read_text(encoding="utf-8")
    creation = re.search(
        r'^\s*venv = virtualenv_create\(libexec, "python3\.12"([^\n)]*)\)$',
        formula,
        re.MULTILINE,
    )
    assert creation is not None
    option = re.search(r"\bsystem_site_packages:\s*(true|false)\b", creation.group(1))
    # Homebrew's reviewed API defaults to system packages, without pip:
    # https://github.com/Homebrew/brew/blob/4704f4bf6fb1df0453da980be7b275b9606ac51c/Library/Homebrew/language/python.rb#L201
    system_site_packages = option is None or option.group(1) == "true"
    environment = tmp_path / "formula-venv"
    venv.EnvBuilder(system_site_packages=system_site_packages, with_pip=False).create(environment)
    executable = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    process = subprocess.run(
        [str(executable), "-I", "-c", textwrap.dedent("""\
            import importlib.metadata
            import json
            from pathlib import Path
            import site
            import sys

            print(json.dumps({
                "prefix": sys.prefix,
                "base_prefix": sys.base_prefix,
                "sys_path": sys.path,
                "site_paths": site.getsitepackages(),
                "user_site_enabled": site.ENABLE_USER_SITE,
                "metadata_roots": sorted({
                    str(Path(distribution.locate_file("")).resolve())
                    for distribution in importlib.metadata.distributions()
                }),
            }))
            """)],
        capture_output=True,
        text=True,
        check=True,
    )
    proof = json.loads(process.stdout)
    configuration = (environment / "pyvenv.cfg").read_text(encoding="utf-8")
    (tmp_path / "virtualenv-isolation-proof.json").write_text(
        json.dumps({"configuration": configuration, **proof}, indent=2) + "\n",
        encoding="utf-8",
    )
    root = environment.resolve()
    assert "include-system-site-packages = false" in configuration
    assert Path(proof["prefix"]).resolve() == root
    assert proof["prefix"] != proof["base_prefix"]
    assert proof["user_site_enabled"] is False
    assert all(Path(path).resolve().is_relative_to(root) for path in proof["site_paths"])
    package_paths = [
        Path(path).resolve() for path in proof["sys_path"]
        if {"site-packages", "dist-packages"} & set(Path(path).parts)
    ]
    assert all(path.is_relative_to(root) for path in package_paths)
    assert all(Path(path).is_relative_to(root) for path in proof["metadata_roots"])


def test_homebrew_cleanup_retains_only_the_reviewed_pillow_proof_inputs():
    formula = FORMULA.read_text(encoding="utf-8")
    declarations = re.findall(r"^  skip_clean (.*?)(?=\n\s*\n)", formula, re.MULTILINE | re.DOTALL)
    assert len(declarations) == 1
    retained = re.findall(r'"([^"\n]+)"', declarations[0])
    metadata = f"libexec/lib/python3.12/site-packages/pillow-{MANIFEST['version']}.dist-info"
    assert retained == [f"{metadata}/direct_url.json", f"{metadata}/RECORD"]


@pytest.mark.parametrize("prefix_mode", ["cellar", "opt", "reinstall"])
def test_homebrew_cleanup_preserves_pillow_proof_across_prefix_aliases(tmp_path, prefix_mode):
    ruby = shutil.which("ruby")
    if ruby is None:
        pytest.skip("The Formula cleanup contract requires an existing system Ruby")
    metadata = Path(f"libexec/lib/python3.12/site-packages/pillow-{MANIFEST['version']}.dist-info")
    retained = [metadata / "direct_url.json", metadata / "RECORD"]
    unrelated = metadata.with_name("wheel-0.46.0.dist-info")
    wrong_version = metadata.with_name(f"pillow-{MANIFEST['base_version']}.dist-info")
    lookalike = metadata.with_name(f"notpillow-{MANIFEST['version']}.dist-info")
    contents = {
        retained[0]: json.dumps({"url": MANIFEST["archive"]["url"]}).encode() + b"\n",
        retained[1]: b"PIL/__init__.py,sha256=fixture,17\n",
        metadata / "INSTALLER": b"pip\n",
        metadata / "METADATA": b"Name: pillow\n",
        metadata / "direct_url.json.extra": b"ordinary file\n",
        unrelated / "INSTALLER": b"pip\n",
        unrelated / "METADATA": b"Name: wheel\n",
    }
    for directory in (unrelated, wrong_version, lookalike):
        contents.update({directory / name: b"unrelated fixture\n" for name in ("direct_url.json", "RECORD")})

    def seed(root):
        for relative, value in contents.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)

    keg = tmp_path / "Cellar" / "omd" / "0.3.0b7"
    backup = keg.with_name(keg.name + ".reinstall")
    opt = tmp_path / "opt" / "omd"
    seed(keg)
    opt.parent.mkdir()
    opt.symlink_to(keg, target_is_directory=True)
    dangling_after_backup = False
    if prefix_mode == "reinstall":
        keg.rename(backup)
        dangling_after_backup = opt.is_symlink() and not opt.exists()
        seed(keg)
    else:
        seed(backup)
    outside = tmp_path / "outside"
    other_keg = keg.with_name("0.3.0b6")
    lookalike_keg = keg.with_name(keg.name + "-other")
    for root in (outside, other_keg, lookalike_keg):
        seed(root)
    prefix = keg if prefix_mode == "cellar" else opt
    probes = {
        "reviewed-direct": {"path": str(keg / retained[0])},
        "reviewed-record": {"path": str(keg / retained[1])},
        "opt-input": {"path": str(opt / retained[0])},
        "backup": {"path": str(backup / retained[0])},
        "outside": {"path": str(outside / retained[0])},
        "other-keg": {"path": str(other_keg / retained[0])},
        "lookalike-keg": {"path": str(lookalike_keg / retained[0])},
        "wrong-pillow-version": {"path": str(keg / wrong_version / "direct_url.json")},
        "unrelated": {"path": str(keg / unrelated / "direct_url.json")},
        "lookalike-metadata": {"path": str(keg / lookalike / "direct_url.json")},
        "other-metadata": {"path": str(keg / metadata / "METADATA")},
        "lookalike-filename": {"path": str(keg / metadata / "direct_url.json.extra")},
        "metadata-directory": {"path": str(keg / metadata)},
        "libexec-directory": {"path": str(keg / "libexec")},
        "prefix-directory": {"path": str(keg)},
        "missing-prefix-reviewed": {"prefix": str(tmp_path / "missing"), "path": str(tmp_path / "missing" / retained[0])},
        "missing-prefix-outside": {"prefix": str(tmp_path / "missing"), "path": str(keg / retained[0])},
    }
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    process = subprocess.run(
        [ruby, "-e", textwrap.dedent("""\
            require "json"
            require "pathname"
            require "set"
            require "find"

            module Language
              module Python
                module Virtualenv; end
              end
            end
            class Formula
              %w[desc homepage url sha256 license head depends_on preserve_rpath].each do |name|
                define_singleton_method(name) { |*args| }
              end
              def self.test; end
              def self.skip_clean_paths
                @skip_clean_paths ||= Set.new
              end
              def self.skip_clean(*paths)
                skip_clean_paths.merge(paths.flatten)
              end
              attr_reader :prefix
              def initialize(prefix)
                @prefix = Pathname.new(prefix)
              end
              # Exact upstream lexical predicate at Homebrew d6042f0e8dd1094cda2685bdfca8d202c6043e5a.
              def skip_clean?(path)
                return true if path.extname == ".la" && self.class.skip_clean_paths.include?(:la)

                to_check = path.relative_path_from(prefix).to_s
                self.class.skip_clean_paths.include? to_check
              end
            end
            load ARGV.fetch(0)
            fixture = JSON.parse(STDIN.read)
            formula = Omd.new(fixture.fetch("prefix"))
            predicates = fixture.fetch("probes").each_with_object({}) do |(name, probe), results|
              instance = Omd.new(probe.fetch("prefix", fixture.fetch("prefix")))
              path = Pathname.new(probe.fetch("path"))
              results[name] = {
                "original" => Formula.instance_method(:skip_clean?).bind(instance).call(path),
                "actual" => instance.skip_clean?(path),
              }
            end
            # The d604 Cleaner metadata loop, using real files; not the full Homebrew Cleaner.
            formula.prefix.realpath.find do |path|
              Find.prune if formula.skip_clean?(path)
              next if path.directory? || path.symlink?
              next unless path.parent.extname == ".dist-info"

              case path.basename.to_s
              when "direct_url.json", "RECORD"
                path.unlink if path.exist?
              when "INSTALLER"
                path.write("brew\\n")
              end
            end
            puts JSON.generate({"ruby_version" => RUBY_VERSION, "predicates" => predicates})
            """), str(FORMULA)],
        input=json.dumps({"prefix": str(prefix), "probes": probes}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 0, process.stderr
    proof = json.loads(process.stdout)
    proof.update({
        "prefix_mode": prefix_mode,
        "prefix": str(prefix),
        "physical_prefix": str(prefix.resolve()),
        "dangling_after_backup": dangling_after_backup,
        "before": {str(path): hashlib.sha256(value).hexdigest() for path, value in before.items()},
        "after": {str(path): hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None for path in before},
    })
    (tmp_path / "cleanup-contract-proof.json").write_text(json.dumps(proof, indent=2) + "\n")
    for name, result in proof["predicates"].items():
        if name not in {"reviewed-direct", "reviewed-record"}:
            assert result["actual"] == result["original"], (name, result)
    for name in ("reviewed-direct", "reviewed-record"):
        assert proof["predicates"][name]["original"] is (prefix_mode == "cellar")
    assert proof["predicates"]["opt-input"]["original"] is (prefix_mode != "cellar")
    assert proof["predicates"]["missing-prefix-reviewed"]["original"] is True
    if prefix_mode == "reinstall":
        assert dangling_after_backup
    for root in (backup, outside, other_keg, lookalike_keg):
        for relative in contents:
            assert (root / relative).read_bytes() == before[root / relative]
    for directory in (unrelated, wrong_version, lookalike):
        for name in ("direct_url.json", "RECORD"):
            assert not (keg / directory / name).exists()
    for directory in (metadata, unrelated):
        assert (keg / directory / "INSTALLER").read_bytes() == b"brew\n"
        assert (keg / directory / "METADATA").read_bytes() == before[keg / directory / "METADATA"]
    assert (keg / metadata / "direct_url.json.extra").read_bytes() == b"ordinary file\n"
    for relative in retained:
        path = keg / relative
        assert proof["after"][str(path)] == proof["before"][str(path)], (prefix_mode, str(path))
        name = "reviewed-direct" if path.name == "direct_url.json" else "reviewed-record"
        assert proof["predicates"][name]["actual"] is True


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
     "missing-imagingmath", "missing-record", "source-url", "source-hash"],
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
    record = None if mismatch == "missing-record" else "PIL/__init__.py,sha256=fixture,17\n"
    distribution = SimpleNamespace(
        version=MANIFEST["version"],
        read_text=lambda filename: {"direct_url.json": json.dumps(origin), "RECORD": record}.get(filename),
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
