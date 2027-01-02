"""Raw-source provenance for formal citations, independent of rendered snippets."""
from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from omd.retrieval import build_answer_context


def _context(tmp_path, text, *, budget=14000):
    path = tmp_path / "ordinary-no-manifest.md"
    original = text.encode("utf-8")
    path.write_bytes(original)
    result = build_answer_context(tmp_path, "Orchid station blue key", max_context_chars=budget)
    assert result.blocks
    assert path.read_bytes() == original
    return result


def _assert_raw_anchor(text, block):
    anchor = next((item for item in block.source_anchors if "Orchid station" in item["quote"]), None)
    assert anchor is not None
    assert set(anchor) == {"version", "quote", "before", "after"}
    assert anchor["version"] == 1
    assert anchor["before"] + anchor["quote"] + anchor["after"] in text
    assert 0 < len(anchor["quote"].encode("utf-16-le")) // 2 <= 4096
    assert len(anchor["before"].encode("utf-16-le")) // 2 <= 64
    assert len(anchor["after"].encode("utf-16-le")) // 2 <= 64
    quote = anchor["quote"].replace("\r\n", "\n").replace("\r", "\n")
    assert quote in block.text.replace("\r\n", "\n").replace("\r", "\n")
    return anchor


def test_actual_no_manifest_retrieval_retains_raw_bom_crlf_unicode_anchor(tmp_path):
    text = "\ufeff---\r\ntitle: Innocent title\r\n---\r\n# A note\r\n\r\nOrchid station uses a blue key on Tuesday. 🌱\r\n第二行仍属于同一段落。\r\n\r\nMy annotation stays separate.\r\n"
    result = _context(tmp_path, text)
    anchor = _assert_raw_anchor(text, result.blocks[0])
    assert anchor["quote"] == "Orchid station uses a blue key on Tuesday. 🌱\r\n第二行仍属于同一段落。"
    assert "\r\n" in anchor["before"]
    assert "\r\n" in anchor["after"]
    assert anchor in result.hits[0].source_anchors
    assert result.hits[0].source_anchor is None  # Two original paragraphs, no arbitrary default.
    assert anchor in json.loads(json.dumps(asdict(result.hits[0]), ensure_ascii=False))["source_anchors"]


def test_source_anchor_survives_property_insertion_without_manifest_or_rewrite(tmp_path):
    body = "# A note\n\nOrchid station uses a blue key on Tuesday.\n\nIndependent personal annotation.\n"
    before = _context(tmp_path, body)
    after_text = "---\ntitle: Changed metadata\ntags: [reviewed]\n---\n" + body
    after = _context(tmp_path, after_text)
    assert [anchor["quote"] for anchor in before.blocks[0].source_anchors] == [
        anchor["quote"] for anchor in after.blocks[0].source_anchors
    ]
    _assert_raw_anchor(after_text, after.blocks[0])


def test_repeated_raw_paragraph_uses_original_surrounding_context(tmp_path):
    quote = "Orchid station uses a blue key on Tuesday."
    text = f"# A note\n\nOriginal context near the first paragraph.\n\n{quote}\n\nDifferent context near the second paragraph.\n\n{quote}\n\nEnd of source.\n"
    result = _context(tmp_path, text)
    anchor = _assert_raw_anchor(text, result.blocks[0])
    assert anchor["quote"] == quote
    assert text.count(quote) == 2
    assert text.count(anchor["before"] + quote + anchor["after"]) == 1


def test_budget_cut_never_retains_anchor_for_a_partial_raw_quote(tmp_path):
    quote = "Orchid station uses a blue key on Tuesday. " + "unabridged source " * 30
    text = "# A note\n\n" + quote + "\n"
    result = _context(tmp_path, text, budget=80)
    assert len(result.blocks[0].text) <= 80
    assert result.blocks[0].source_anchor is None
    assert result.blocks[0].source_anchors == ()
    assert result.hits[0].source_anchor is None


def test_cleaned_markdown_does_not_become_a_fabricated_raw_anchor(tmp_path):
    text = "# A note\n\nOrchid **station** uses a [blue key](https://example.invalid/key) on Tuesday.\n"
    result = _context(tmp_path, text)
    assert result.blocks[0].source_anchor is None
    assert result.blocks[0].source_anchors == ()


def test_utf16_overlength_paragraph_stays_note_only(tmp_path):
    text = "# A note\n\nOrchid station blue key " + "🌱" * 2100 + "\n"
    result = _context(tmp_path, text)
    assert result.blocks[0].source_anchor is None
    assert result.blocks[0].source_anchors == ()


@pytest.mark.parametrize("extra,retained", [(0, True), (1, False)])
def test_quote_boundary_uses_utf16_units_not_python_character_count(tmp_path, extra, retained):
    prefix = "Orchid station blue key "
    remaining = 4096 - len(prefix)
    quote = prefix + "🌱" * (remaining // 2) + "x" * (remaining % 2 + extra)
    assert len(quote) < 2800  # Entire paragraph survives the evidence budget.
    result = _context(tmp_path, "# A note\n\n" + quote + "\n")
    assert (result.blocks[0].source_anchor is not None) is retained
    if retained:
        assert result.blocks[0].source_anchor["quote"] == quote


def test_raw_context_never_splits_astral_characters_or_crlf(tmp_path):
    text = "# A note\r\n\r\n" + "🌱" * 40 + "\r\n\r\nOrchid station blue key.\r\n\r\n" + "🌿" * 40 + "\r\n"
    result = _context(tmp_path, text)
    anchor = _assert_raw_anchor(text, result.blocks[0])
    assert not anchor["before"].startswith("\n")
    assert not anchor["after"].endswith("\r")


def test_long_selected_section_anchors_an_entire_surviving_raw_paragraph(tmp_path):
    text = "# A note\n\n" + "Unrelated introductory detail.\n\n" * 140 + "Orchid station uses a blue key on Tuesday.\n\n" + "Trailing filler.\n\n" * 140
    result = _context(tmp_path, text, budget=900)
    anchor = _assert_raw_anchor(text, result.blocks[0])
    assert anchor["quote"] == "Orchid station uses a blue key on Tuesday."
    assert "…" in result.blocks[0].text


def test_anchors_do_not_expand_semantic_model_input_or_evidence_budget(tmp_path, monkeypatch):
    import omd.retrieval as retrieval

    text = "# A note\r\n\r\nOrchid station uses a blue key on Tuesday. 🌱\r\n\r\nMy independent annotation.\r\n"
    path = tmp_path / "ordinary.md"
    original = text.encode("utf-8")
    path.write_bytes(original)
    calls = []

    def score_map(query, texts, config):
        calls.append((query, list(texts)))
        return [0.8] * len(texts)

    monkeypatch.setattr(retrieval, "_semantic_score_map", score_map)
    config = retrieval.SemanticRecallConfig(host="http://127.0.0.1:11434", model="synthetic-embedding")
    with_anchors = retrieval.build_answer_context(tmp_path, "Orchid station blue key", semantic_config=config)
    input_with_anchors = list(calls)
    calls.clear()
    monkeypatch.setattr(retrieval, "_raw_source_anchors", lambda *args: ())
    without_anchors = retrieval.build_answer_context(tmp_path, "Orchid station blue key", semantic_config=config)
    assert input_with_anchors == calls
    assert [block.text for block in with_anchors.blocks] == [block.text for block in without_anchors.blocks]
    assert with_anchors.blocks[0].source_anchors
    assert without_anchors.blocks[0].source_anchors == ()
    assert path.read_bytes() == original


def test_same_file_distinct_paragraphs_keep_explicit_choices_not_a_representative(tmp_path):
    first = "Orchid station uses a blue key on Tuesday."
    second = "Orchid station keeps a blue key in the greenhouse on Friday."
    text = "# A note\r\n\r\n" + first + "\r\n\r\n" + second + "\r\n"
    result = _context(tmp_path, text)
    assert len(result.blocks) == 1
    assert [anchor["quote"] for anchor in result.blocks[0].source_anchors] == [first, second]
    assert result.blocks[0].source_anchor is None
    assert [anchor["quote"] for anchor in result.hits[0].source_anchors] == [first, second]
    assert result.hits[0].source_anchor is None
    for anchor in result.hits[0].source_anchors:
        assert anchor["before"] + anchor["quote"] + anchor["after"] in text


def test_large_section_count_indexes_raw_source_once(tmp_path, monkeypatch):
    import omd.retrieval as retrieval

    text = "# A note\n\n" + "\n\n".join(f"## Section {number}\n\nOrchid station blue key fact {number}." for number in range(1000))
    (tmp_path / "many-sections.md").write_text(text, encoding="utf-8")
    calls = []
    original = retrieval._raw_source

    def tracked(body, **kwargs):
        calls.append(len(body))
        return original(body, **kwargs)

    monkeypatch.setattr(retrieval, "_raw_source", tracked)
    result = retrieval.build_answer_context(tmp_path, "Orchid station blue key")
    assert result.blocks
    assert calls == [len(text)]


def test_many_surviving_paragraph_choices_are_bounded(tmp_path):
    text = "# A note\n\n" + "\n\n".join(f"Orchid station blue key fact {number}." for number in range(40)) + "\n"
    result = _context(tmp_path, text)
    assert len(result.blocks[0].source_anchors) == 16
    assert len(result.hits[0].source_anchors) == 16
    assert result.blocks[0].source_anchor is None
    assert result.hits[0].source_anchor is None
    for anchor in result.hits[0].source_anchors:
        assert anchor["quote"] in result.blocks[0].text


@pytest.mark.parametrize("prefix", ["", "\ufeff", "\ufeff---\r\ntitle: Innocent title\r\n---\r\n"])
def test_first_body_paragraph_keeps_actual_file_boundary_context(tmp_path, prefix):
    quote = "Orchid station uses a blue key on Tuesday. 🌱"
    text = prefix + quote
    result = _context(tmp_path, text)
    anchor = _assert_raw_anchor(text, result.blocks[0])
    assert anchor["quote"] == quote
    assert anchor["before"] == prefix
    assert anchor["after"] == ""
    assert result.blocks[0].source_anchor == anchor
