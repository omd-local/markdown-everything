"""Exercise the actual optional document converter in its installed environment."""

import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


def _write_source(source: Path, text: str) -> None:
    if source.suffix == ".html":
        source.write_text(f"<!doctype html><html><body><h1>{text}</h1></body></html>")
    elif source.suffix == ".pdf":
        content = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET\n"
        objects = [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            f"<< /Length {len(content)} >>\nstream\n{content}endstream",
        ]
        pdf = b"%PDF-1.4\n"
        offsets = []
        for number, obj in enumerate(objects, start=1):
            offsets.append(len(pdf))
            pdf += f"{number} 0 obj\n{obj}\nendobj\n".encode("ascii")
        xref_offset = len(pdf)
        pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
        for offset in offsets:
            pdf += f"{offset:010d} 00000 n \n".encode("ascii")
        pdf += (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
        source.write_bytes(pdf)
    else:
        assert source.suffix == ".docx"
        with zipfile.ZipFile(source, "w") as document:
            document.writestr(
                "[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" '
                'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.document.main+xml"/></Types>',
            )
            document.writestr(
                "_rels/.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'officeDocument" Target="word/document.xml"/></Relationships>',
            )
            document.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
            )


@pytest.mark.parametrize("extension", ["html", "pdf", "docx"])
def test_installed_document_converter_preserves_source_and_extracts_text(tmp_path, extension):
    if importlib.util.find_spec("markitdown") is None:
        message = "Optional MarkItDown dependency is missing from the test environment"
        if os.environ.get("OMD_REQUIRE_CONVERTER_SMOKE") == "1":
            pytest.fail(message)
        pytest.skip(message)

    venv_bin = Path(sys.executable).parent
    home = tmp_path / "home"
    home.mkdir()
    # Isolate user configuration and credentials; no AI flags or external inputs.
    environment = {
        "PATH": f"{venv_bin}{os.pathsep}{os.defpath}",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
    }
    assert shutil.which("markitdown", path=environment["PATH"]) == str(venv_bin / "markitdown")
    source = tmp_path / f"source.{extension}"
    expected = f"OMD real {extension.upper()} converter smoke"
    _write_source(source, expected)
    original = source.read_bytes()
    output = tmp_path / "converted.md"
    assert not output.exists()

    result = subprocess.run(
        [sys.executable, "-I", "-m", "omd", str(source), "-o", str(output), "--agent-safe"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.is_file(), result.stdout + result.stderr
    assert expected in output.read_text(encoding="utf-8")
    assert source.read_bytes() == original
