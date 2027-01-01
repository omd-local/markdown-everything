"""Regression coverage for repeat captures in the read-only Ask path."""
from pathlib import Path

import pytest

from omd import retrieval
from omd._manifest import write_manifest_for_output


def _save(root: Path, path: str, text: str, source: str = "guide", *, status="inbox"):
    note = root / path
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"---\nomd_home_status: {status}\n---\n# Field guide\n\n{text}\n", encoding="utf-8")
    return write_manifest_for_output(
        note, source="https://example.invalid/" + source, backend="synthetic", untrusted=True
    )


@pytest.mark.parametrize("order", ["AB", "BA"])
@pytest.mark.parametrize("target", ["A", "B"])
@pytest.mark.parametrize("shared", [True, False])
def test_ask_keeps_the_matching_capture(tmp_path, order, target, shared):
    for name in order:
        _save(tmp_path, name + ".md", "Azurecactus" if name == target else "Orchid", "guide" if shared else name)
    expected = target + ".md"
    assert retrieval.search_notes(tmp_path, "Azurecactus")[0].path == expected
    ctx = retrieval.build_answer_context(tmp_path, "Azurecactus")
    assert [(b.path, "Azurecactus" in b.text) for b in ctx.blocks] == [(expected, True)]


@pytest.mark.parametrize("shared", [True, False])
def test_two_excerpts_keep_paths_and_distinguish_origin(tmp_path, shared):
    _save(tmp_path, "A.md", "Azurecactus is at the east gate.")
    _save(tmp_path, "B.md", "Amberwillow is at the west gate.", "guide" if shared else "map")
    ctx = retrieval.build_answer_context(tmp_path, "Azurecactus Amberwillow")
    assert {b.path for b in ctx.blocks} == {"A.md", "B.md"}
    assert len({b.source_group for b in ctx.blocks}) == (1 if shared else 2)
    assert all(b.source_group.startswith("g") and len(b.source_group) < 5 for b in ctx.blocks)
    assert not retrieval.build_answer_context(tmp_path, "Unrecordedgate").blocks


def test_review_state_does_not_consume_the_budget_and_edits_still_count(tmp_path):
    for i in range(35):
        _save(tmp_path, f"{i}.md", "Azurecactus.", status="reviewed" if i % 2 else "inbox")
    _save(tmp_path, "Z.md", "Amberwillow.")
    ctx = retrieval.build_answer_context(tmp_path, "Azurecactus Amberwillow", candidate_limit=2)
    assert len(ctx.blocks) == 2 and any(b.path == "Z.md" for b in ctx.blocks)
    with (tmp_path / "9.md").open("a", encoding="utf-8") as stream:
        stream.write("My own note about Riverdaisy.")
    assert retrieval.build_answer_context(tmp_path, "Riverdaisy").hits[0].path == "9.md"


def test_identical_passages_merge_only_for_the_same_origin(tmp_path):
    for path, extra in [("A.md", "East"), ("B.md", "West")]:
        _save(tmp_path, path, "## Maps\n\nAzurecactus at gate 8.\n\n## Other\n\n" + extra)
    _save(tmp_path, "C.md", "## Maps\n\nAzurecactus at gate 8.\n\n## Other\n\nEast", "map")
    ctx = retrieval.build_answer_context(tmp_path, "Azurecactus")
    assert len(ctx.blocks) == len({b.source_group for b in ctx.blocks}) == 2
    assert "C.md" in {b.path for b in ctx.blocks}


def test_independent_origins_have_priority_for_two_source_queries(tmp_path):
    for name, count in zip("ABC", ["six", "two", "ten"]):
        _save(tmp_path, name + ".md", f"Blueferry carries {count} people.", "guide" if name != "C" else "map")
    ctx = retrieval.build_answer_context(tmp_path, "Blueferry supported by both sources", block_limit=2)
    assert len(ctx.blocks) == 2
    assert len({b.source_group for b in ctx.blocks}) == 2


def test_hybrid_scoring_respects_current_vault_and_live_revision(tmp_path, monkeypatch):
    allowed = tmp_path / "Work"
    _save(tmp_path / "Private", "B.md", "PrivateMarker remains out of scope.")
    _save(allowed, "A.md", "Orchid at gate 2.")
    first = _save(allowed, "B.md", "Bonfire at gate 1.")
    observed = []

    def score(notes, query, config):
        observed.extend(n.body for n in notes)
        return {n.path: 0.99 if "Bonfire" in n.body else 0.0 for n in notes}

    monkeypatch.setattr(retrieval, "_semantic_note_scores", score)
    config = retrieval.SemanticRecallConfig(host="http://127.0.0.1:11434", model="fixture")
    ctx = retrieval.build_answer_context(allowed, "Bonfire", semantic_config=config)
    assert ctx.retrieval_mode == "hybrid" and ctx.blocks[0].path == "B.md"
    second = _save(allowed, "B.md", "Cancelled.")
    assert first["capture_id"] == second["capture_id"] and first["content_checksum"] != second["content_checksum"]
    assert not retrieval.build_answer_context(allowed, "Bonfire", semantic_config=config).blocks
    assert not any("PrivateMarker" in text for text in observed)


def test_exact_chinese_cue_inside_a_recaptured_sentence(tmp_path):
    _save(tmp_path, "A.md", "入口在北侧的旧门。")
    _save(tmp_path, "B.md", "入口改到北门。")
    ctx = retrieval.build_answer_context(tmp_path, "北门")
    assert [b.path for b in ctx.blocks] == ["B.md"]
    assert "改到北门" in ctx.blocks[0].text
    assert not retrieval.build_answer_context(tmp_path, "南门").blocks


@pytest.mark.parametrize("bom", ["", "\ufeff"])
@pytest.mark.parametrize("closing", ["---", "..."])
def test_review_metadata_is_not_an_excerpt(tmp_path, bom, closing):
    body = "# Workshop\n\nEastpier is open.\n\n---\n\nMy own annotation.\n"
    for name, status in [("A", "inbox"), ("B", "reviewed")]:
        path = tmp_path / (name + ".md")
        text = f"{bom}---\ntitle: Field guide\nomd_home_status: {status}\n{closing}\n{body}"
        path.write_text(text, encoding="utf-8")
        write_manifest_for_output(path, source="https://example.invalid/guide", backend="synthetic", untrusted=True)
        assert retrieval._frontmatter_body(text) == body
        assert retrieval._simple_frontmatter(text)["title"] == ("Field guide",)
    ctx = retrieval.build_answer_context(tmp_path, "Eastpier")
    assert len(ctx.hits) == 1
    assert not retrieval.build_answer_context(tmp_path, "reviewed").blocks
    assert retrieval.build_answer_context(tmp_path, "annotation").blocks


def test_indented_dots_and_unclosed_headers_do_not_truncate_text():
    text = "\ufeff---\nlabel: |\n  ...\ntitle: Field guide\n"
    assert retrieval._frontmatter_body(text) == text.removeprefix("\ufeff")
    assert not retrieval._simple_frontmatter(text)
    closed = text + "...\nReal notes.\n"
    assert retrieval._frontmatter_body(closed) == "Real notes.\n"
    assert retrieval._simple_frontmatter(closed)["title"] == ("Field guide",)


@pytest.mark.parametrize("depth", ["##", "###"])
def test_annotation_heading_does_not_hide_or_merge_the_introduction(tmp_path, depth):
    _save(tmp_path, "B.md", f"Eastjetty opens at 08:30.\n\n{depth} 我的批注\n\nIrisbadge 尚未确认。")
    for cue, excluded in [("Eastjetty", "Irisbadge"), ("Irisbadge", "Eastjetty")]:
        ctx = retrieval.build_answer_context(tmp_path, cue)
        assert len(ctx.blocks) == 1
        assert cue in ctx.blocks[0].text and excluded not in ctx.blocks[0].text
    combined = retrieval.build_answer_context(tmp_path, "Eastjetty Irisbadge")
    assert len(combined.blocks) == 2
    assert len({b.source_group for b in combined.blocks}) == 1


def test_first_review_of_a_bom_note_preserves_its_effective_body():
    body = "# Harbour\n\nOriginal excerpt.\n"
    reviewed = "\ufeff---\nomd_home_status: inbox\n---\n" + body
    assert retrieval._frontmatter_body("\ufeff" + body) == retrieval._frontmatter_body(reviewed) == body


@pytest.mark.parametrize("prefix", ["", "---\ntitle: Dock\n---\n", "# Dock\n"])
@pytest.mark.parametrize("depth", ["##", "###"])
def test_appending_an_annotation_keeps_the_opening_paragraph_searchable(tmp_path, prefix, depth):
    note = tmp_path / "Report.md"
    original = prefix + "Orangestar meets at 08:30. 入口改到北门。\n"
    note.write_text(original, encoding="utf-8")
    write_manifest_for_output(
        note, source="https://example.invalid/dock", backend="synthetic", untrusted=True
    )
    before = retrieval.build_answer_context(tmp_path, "Orangestar")
    assert len(before.blocks) == 1 and "08:30" in before.blocks[0].text

    edited = original + f"\n{depth} My annotation\n\nGreenleafbus prefers 18:00.\n"
    note.write_text(edited, encoding="utf-8")
    for cue in ("Orangestar", "北门"):
        result = retrieval.build_answer_context(tmp_path, cue)
        assert [b.text for b in result.blocks] == [before.blocks[0].text]
    annotation = retrieval.build_answer_context(tmp_path, "Greenleafbus")
    assert len(annotation.blocks) == 1
    assert "18:00" in annotation.blocks[0].text and "08:30" not in annotation.blocks[0].text
    assert note.read_text(encoding="utf-8") == edited
