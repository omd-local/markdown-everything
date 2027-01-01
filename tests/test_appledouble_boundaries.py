"""Filesystem metadata must not become an imported document or output."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import os
import zipfile

import pytest
from setuptools import Distribution


def _metadata(path: Path) -> None:
    path.write_bytes(b"\x00\x05\x16\x07\xff\xffAppleDouble metadata\x00")


def test_capture_directory_ignores_appledouble_inputs(tmp_path, capsys):
    from omd.capture import batch_targets

    source = tmp_path / "source.html"
    source.write_text("<h1>Source</h1>")
    _metadata(tmp_path / "._source.html")
    _metadata(tmp_path / "._video.mp4")
    assert batch_targets(tmp_path) == [str(source)]
    assert "._video.mp4" not in capsys.readouterr().err


def test_directory_conversion_ignores_appledouble_inputs(tmp_path):
    from omd.cli import _directory_conversion_pairs

    source = tmp_path / "source.html"
    source.write_text("<h1>Source</h1>")
    _metadata(tmp_path / "._source.html")
    output = tmp_path / "output"
    assert _directory_conversion_pairs(tmp_path, output) == [(source, output / "source.md")]


def test_inbox_ignores_metadata_but_validates_real_sidecars(tmp_path):
    from omd.inbox import InboxItem
    from omd.inbox_workflow import list_inbox_items, load_inbox_item, save_inbox_item

    item = InboxItem(
        capture_surface="my_note", provenance_kind="authored", title="Exact source",
        raw_content="Keep this source", source_locator={"kind": "manual"},
        captured_at="2026-07-19T00:00:00Z",
    )
    note = save_inbox_item(tmp_path, item)
    _metadata(note.parent / ("._" + note.with_suffix(".omd.json").name))
    assert [entry.item_id for entry in list_inbox_items(tmp_path)] == [item.item_id]
    assert load_inbox_item(tmp_path, item.item_id).raw_content == item.raw_content
    (note.parent / "broken.omd.json").write_text("{malformed")
    with pytest.raises(ValueError, match="invalid Inbox sidecar"):
        list_inbox_items(tmp_path)


@pytest.mark.parametrize("suffix", [".md", ".Rmd"])
def test_mcp_output_ignores_appledouble(tmp_path, suffix):
    from omd.mcp_server import _read_markdown_outputs

    note = tmp_path / ("source" + suffix)
    note.write_text("# Exact source\n")
    _metadata(tmp_path / ("._source" + suffix))
    markdown, files = _read_markdown_outputs(tmp_path)
    assert "# Exact source" in markdown
    assert [entry["name"] for entry in files] == [note.name]


def test_ui_preview_and_download_ignore_appledouble(tmp_path, monkeypatch):
    from omd import ui

    output = tmp_path / "output"
    output.mkdir()
    (output / "source.md").write_text("# Exact source\n")
    _metadata(output / "._source.md")
    monkeypatch.setattr(ui, "DOWNLOAD_STAGING", tmp_path / "downloads")
    preview, _path = ui._preview_output(output)
    assert "Markdown/RMarkdown files: 1" in preview
    assert "._source.md" not in preview
    archive_path = ui._download_value_for_output(output)
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.namelist() == ["source.md"]
        assert archive.read("source.md") == b"# Exact source\n"


def test_ui_retention_counts_documents_instead_of_metadata(tmp_path):
    from omd.ui import _prune_staging_directory

    for index in range(4):
        note = tmp_path / f"recent-{index}.md"
        note.write_text(str(index))
        os.utime(note, (1_700_000_100 + index * 10,) * 2)
        _metadata(tmp_path / ("._" + note.name))
    _prune_staging_directory(
        tmp_path, now=1_700_000_200, max_age_seconds=1_000, max_files=2,
    )
    assert sorted(path.name for path in tmp_path.iterdir() if not path.name.startswith("._")) == [
        "recent-2.md", "recent-3.md",
    ]


def test_install_metadata_is_clean_before_wheel_conversion(tmp_path, monkeypatch):
    spec = spec_from_file_location("omd_packaging_metadata", Path(__file__).parents[1] / "setup.py")
    packaging = module_from_spec(spec)
    spec.loader.exec_module(packaging)
    command_class = getattr(packaging, "install_egg_info", None)
    assert command_class is not None, "installed metadata needs cleanup before egg2dist"
    target = tmp_path / "installed.egg-info"

    def install(command):
        target.mkdir()
        (target / "requires.txt").write_text("kept-dependency\n")
        _metadata(target / "._requires.txt")
        command.target = str(target)

    monkeypatch.setattr(packaging._install_egg_info, "run", install)
    command = command_class(Distribution())
    command.run()
    assert (target / "requires.txt").read_text() == "kept-dependency\n"
    assert not list(target.rglob("._*"))


def test_completed_wheel_is_discoverable_without_touching_source_metadata(tmp_path, monkeypatch):
    spec = spec_from_file_location("omd_packaging_archive", Path(__file__).parents[1] / "setup.py")
    packaging = module_from_spec(spec)
    spec.loader.exec_module(packaging)
    output = tmp_path / "generated-dist"
    output.mkdir()
    wheel = output / "example-1.0-py3-none-any.whl"
    source_metadata = tmp_path / "._original-source.md"
    _metadata(source_metadata)
    original_metadata = source_metadata.read_bytes()

    def create_archive(command):
        # This companion appears after write_wheelfile, when the archive closes.
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("example/__init__.py", "KEEP_SOURCE = True\n")
        _metadata(output / ("._" + wheel.name))

    monkeypatch.setattr(packaging._bdist_wheel, "run", create_archive)
    command = packaging.bdist_wheel(Distribution())
    command.dist_dir = str(output)
    command.run()
    # PEP 517's backend requires exactly one filename ending in .whl.
    assert [name for name in os.listdir(output) if name.endswith(".whl")] == [wheel.name]
    with zipfile.ZipFile(wheel) as archive:
        assert archive.read("example/__init__.py") == b"KEEP_SOURCE = True\n"
    assert source_metadata.read_bytes() == original_metadata
