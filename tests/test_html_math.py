from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest


HTML = (
    "<p>OUTSIDE_BEFORE</p><ul><li><blockquote><p>HEAD $$\n"
    "a_1\n\nb_2\n$$ TAIL</p></blockquote>"
    "<p>ITEM_SIBLING</p></li><li>SECOND_ITEM</li></ul><p>OUTSIDE_AFTER</p>"
)
RESTORED = "* > HEAD $$\n  > a_1\n  > \n  > b_2\n  > $$ TAIL\n\n  ITEM_SIBLING\n"

MALFORMED_HTML = [
    b"<![BOGUS]><p>ordinary words</p>",
    b"<![BOGUS]><p>$x_1$</p>",
    b"<table><tr><td><![BOGUS]>$x_1$</td></tr></table>",
    b"<code><![BOGUS]>$x_1$</code>",
    b"<![><p>ordinary tail</p>",
    b"<p>$n_3$</p><![123]><p>tail</p>",
]


@pytest.fixture(params=[
    "unknown status keyword 'BOGUS' in marked section",
    "expected name token at '<![>'",
])
def refused_math_parser(monkeypatch, request):
    """Keep the fallback contract covered when newer Python accepts the HTML."""
    from omd import _html_math

    def refuse(_parser, _source):
        raise AssertionError(request.param)

    monkeypatch.setattr(_html_math._MathHTML, "feed", refuse)


@pytest.mark.parametrize("operation", ["route", "capture"])
def test_local_html_math_is_reached_by_route_and_capture(tmp_path, monkeypatch, operation):
    from omd import capture, cli

    source = tmp_path / "quoted-math.html"
    source.write_text(HTML, encoding="utf-8")
    prepared: list[Path] = []

    def fake_run(command, *, capture_output, text):
        assert capture_output and text
        staged = Path(command[1])
        assert staged != source, "eligible HTML must reach the guarded adapter"
        prepared.append(staged)
        protected = staged.read_text(encoding="utf-8")
        assert "a_1" not in protected
        token = re.search(r"OMDMATH[0-9a-f]+", protected)
        assert token is not None
        return SimpleNamespace(
            returncode=0,
            stdout=f"* > HEAD {token.group()} TAIL\n\n  ITEM_SIBLING\n",
            stderr="",
        )

    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fixture/markitdown")
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    if operation == "route":
        output = tmp_path / "out.md"
        assert cli.route_markitdown(str(source), output) == 0
    else:
        result = capture.capture_one(
            str(source), tmp_path / "vault", memory_cards=False, polish_md=False,
        )
        assert result.return_code == 0
        output = result.output_path
        assert output.with_suffix(".omd.json").is_file()
    assert RESTORED in output.read_text(encoding="utf-8")
    assert source.read_text(encoding="utf-8") == HTML
    assert len(prepared) == 1
    assert not prepared[0].exists()
    assert not prepared[0].parent.exists()


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("plain.html", b"<p>ordinary words and $5</p>"),
        ("table.html", b"<table><tr><td>$x_1$</td></tr></table>"),
        ("table-and-math.html", b"<p>$x_1$</p><table><tr><td>cell</td></tr></table>"),
        ("code.html", b"<pre>$$x_1$$</pre><code>\\(y_2\\)</code>"),
        ("legacy.html", b"<p>\xff $x_1$</p>"),
        ("source.txt", b"<p>$x_1$</p>"),
    ],
)
def test_local_html_guard_keeps_ineligible_conversion_unchanged(tmp_path, monkeypatch, name, content):
    from omd import cli

    source = tmp_path / name
    source.write_bytes(content)
    calls = []

    def fake_run(command, *, capture_output, text):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="unchanged converter output\n", stderr="")

    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fixture/markitdown")
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    output = tmp_path / "output.md"
    assert cli.route_markitdown(str(source), output) == 0
    assert calls == [["/fixture/markitdown", str(source)]]
    assert output.read_text(encoding="utf-8") == "unchanged converter output\n"
    assert source.read_bytes() == content


@pytest.mark.parametrize("failure", ["nonzero", "spawn"])
def test_guarded_conversion_failure_keeps_existing_output_and_removes_staging(
    tmp_path, monkeypatch, failure,
):
    from omd import cli

    source = tmp_path / "math.html"
    source.write_text("<p>$x_1$</p>", encoding="utf-8")
    output = tmp_path / "output.md"
    output.write_text("existing draft\n", encoding="utf-8")
    staged: list[Path] = []

    def fail_run(command, *, capture_output, text):
        staged.append(Path(command[1]))
        assert staged[-1].is_file()
        if failure == "spawn":
            raise OSError("converter unavailable")
        return SimpleNamespace(returncode=2, stdout="partial", stderr="conversion failed")

    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fixture/markitdown")
    monkeypatch.setattr(cli.subprocess, "run", fail_run)
    if failure == "spawn":
        with pytest.raises(OSError, match="converter unavailable"):
            cli.route_markitdown(str(source), output)
    else:
        assert cli.route_markitdown(str(source), output) == 2
    assert output.read_text(encoding="utf-8") == "existing draft\n"
    assert len(staged) == 1
    assert not staged[0].exists()
    assert not staged[0].parent.exists()


@pytest.mark.parametrize("operation", ["route", "capture"])
def test_local_html_math_with_installed_converter(tmp_path, monkeypatch, operation):
    """Exercise the real converter when a conversion extra/CLI is installed."""
    from omd import capture, cli

    executable = shutil.which("markitdown")
    if executable is None:
        pytest.skip("the optional external MarkItDown CLI is not installed")
    real_which = shutil.which
    monkeypatch.setattr(
        cli.shutil, "which",
        lambda name: executable if name == "markitdown" else real_which(name),
    )
    source = tmp_path / "quoted-math.html"
    source.write_text(HTML, encoding="utf-8")
    if operation == "route":
        output = tmp_path / "out.md"
        assert cli.route_markitdown(str(source), output) == 0
    else:
        result = capture.capture_one(
            str(source), tmp_path / "vault", memory_cards=False, polish_md=False,
        )
        assert result.return_code == 0
        output = result.output_path
    markdown = output.read_text(encoding="utf-8")
    assert re.search(r"[*+-] > HEAD \$\$\n  > a_1\n  >[ \t]*\n  > b_2\n  > \$\$ TAIL", markdown)
    assert "a\\_1" not in markdown and "b\\_2" not in markdown
    assert "OMDMATH" not in markdown
    assert source.read_text(encoding="utf-8") == HTML


@pytest.mark.parametrize("content", MALFORMED_HTML)
@pytest.mark.parametrize("operation", ["route", "capture"])
def test_parser_refusal_keeps_original_converter_path(
    tmp_path, monkeypatch, refused_math_parser, content, operation,
):
    from omd import capture, cli

    source = tmp_path / "malformed.html"
    source.write_bytes(content)
    calls = []

    def fake_run(command, *, capture_output, text):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="legacy converter body\n", stderr="")

    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fixture/markitdown")
    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    if operation == "route":
        output = tmp_path / "output.md"
        assert cli.route_markitdown(str(source), output) == 0
        assert output.read_text(encoding="utf-8") == "legacy converter body\n"
    else:
        result = capture.capture_one(
            str(source), tmp_path / "vault", memory_cards=False, polish_md=False,
        )
        assert result.return_code == 0
        output = result.output_path
        assert output.read_text(encoding="utf-8").endswith(
            "## Full Content\n\nlegacy converter body\n",
        )
    assert calls == [["/fixture/markitdown", str(source)]]
    assert source.read_bytes() == content
    assert "OMDMATH" not in output.read_text(encoding="utf-8")


@pytest.mark.parametrize("failure", ["nonzero", "spawn", "write"])
def test_parser_refusal_does_not_retry_failed_converter(
    tmp_path, monkeypatch, refused_math_parser, failure,
):
    from omd import _io, cli

    source = tmp_path / "malformed.html"
    source.write_bytes(MALFORMED_HTML[1])
    output = tmp_path / "output.md"
    output.write_text("existing draft\n", encoding="utf-8")
    calls = []

    def fail_run(command, *, capture_output, text):
        calls.append(command)
        if failure == "spawn":
            raise OSError("converter unavailable")
        return SimpleNamespace(
            returncode=0 if failure == "write" else 2,
            stdout="partial", stderr="conversion failed",
        )

    def fail_write(_path, _text):
        raise OSError("output unavailable")

    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fixture/markitdown")
    monkeypatch.setattr(cli.subprocess, "run", fail_run)
    if failure == "write":
        monkeypatch.setattr(_io, "write_atomic", fail_write)
    if failure == "spawn":
        with pytest.raises(OSError, match="converter unavailable"):
            cli.route_markitdown(str(source), output)
    elif failure == "write":
        with pytest.raises(OSError, match="output unavailable"):
            cli.route_markitdown(str(source), output)
    else:
        assert cli.route_markitdown(str(source), output) == 2
    assert calls == [["/fixture/markitdown", str(source)]]
    assert output.read_text(encoding="utf-8") == "existing draft\n"
    assert source.read_bytes() == MALFORMED_HTML[1]


@pytest.mark.parametrize("message", [
    "unexpected programming error",
    "unexpected call to parse_marked_section()",
    "unknown status keyword without the marked-section suffix",
])
def test_unexpected_preprocessor_assertion_is_not_hidden(tmp_path, monkeypatch, message):
    from omd import _html_math

    source = tmp_path / "math.html"
    source.write_text("<p>$x_1$</p>", encoding="utf-8")

    def fail_protection(_text):
        raise AssertionError(message)

    monkeypatch.setattr(_html_math, "protect_math", fail_protection)
    with pytest.raises(AssertionError) as error:
        _html_math.convert_local_html(str(source), "/fixture/markitdown")
    assert str(error.value) == message


@pytest.mark.parametrize("content", MALFORMED_HTML)
@pytest.mark.parametrize("operation", ["route", "capture"])
def test_parser_refusal_with_installed_converter(tmp_path, monkeypatch, content, operation):
    from omd import _html_math, capture, cli

    executable = shutil.which("markitdown")
    if executable is None:
        pytest.skip("the optional external MarkItDown CLI is not installed")
    source = tmp_path / "malformed.html"
    source.write_bytes(content)
    try:
        _protected, restore = _html_math.protect_math(content.decode("utf-8"))
    except AssertionError:
        restore = {}
    real_run = subprocess.run
    baseline = real_run([executable, str(source)], capture_output=True, text=True)
    assert baseline.returncode == 0
    calls = []

    def recorded_run(command, *, capture_output, text):
        calls.append(command)
        return real_run(command, capture_output=capture_output, text=text)

    real_which = shutil.which
    monkeypatch.setattr(
        cli.shutil, "which",
        lambda name: executable if name == "markitdown" else real_which(name),
    )
    monkeypatch.setattr(cli.subprocess, "run", recorded_run)
    if operation == "route":
        output = tmp_path / "output.md"
        assert cli.route_markitdown(str(source), output) == baseline.returncode
        if not restore:
            assert output.read_text(encoding="utf-8") == baseline.stdout
    else:
        result = capture.capture_one(
            str(source), tmp_path / "vault", memory_cards=False, polish_md=False,
        )
        assert result.return_code == baseline.returncode
        output = result.output_path
        if not restore:
            normalized = capture.normalize_captured_markdown(capture._strip_frontmatter(baseline.stdout))
            assert output.read_text(encoding="utf-8").endswith(
                "## Full Content\n\n" + normalized.lstrip(),
            )
    if restore:
        # Some Python patch releases accept the same declaration. The normal
        # eligible math path should then enhance it instead of forcing fallback.
        markdown = output.read_text(encoding="utf-8")
        for formula in restore.values():
            assert formula in markdown and formula.replace("_", "\\_") not in markdown
        assert len(calls) == 1 and calls[0][0] == executable
        staged = Path(calls[0][1])
        assert staged != source and not staged.exists() and not staged.parent.exists()
    else:
        assert calls == [[executable, str(source)]]
    assert source.read_bytes() == content
    assert "OMDMATH" not in output.read_text(encoding="utf-8")
