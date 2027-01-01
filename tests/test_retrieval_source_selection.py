"""Public, synthetic holdouts for bounded multi-source qualification."""
from __future__ import annotations

import pytest


def _write(root, name, title, body, *, topic="", field="topic", role=""):
    metadata = f"title: {title}\n"
    if topic:
        metadata += f"{field}: {topic}\n"
    if role:
        metadata += f"benchmark_role: {role}\n"
    path = root / name
    path.write_text(f"---\n{metadata}---\n# {title}\n\n{body}\n", encoding="utf-8")
    return path


def _pair(root, subject, *, names=("alpha.md", "omega.md"), order="AB", field="topic"):
    data = {
        "A": (names[0], f"{subject.title()} routine", (f"The {subject} routine has a careful preparation sequence. " * 40)),
        "B": (names[1], "Field observations", f"The {subject} needs a gentle adjustment after observation."),
    }
    for key in order:
        name, title, body = data[key]
        _write(root, name, title, body, topic=f"{subject} practice", field=field)
    return set(names)


def _paths(context):
    return {block.path for block in context.blocks}


@pytest.mark.parametrize("subject", ["espresso", "orchid"])
@pytest.mark.parametrize("order", ["AB", "BA"])
@pytest.mark.parametrize("names", [("alpha.md", "omega.md"), ("renamed-z.md", "renamed-b.md")])
def test_explicit_summary_keeps_a_weak_real_source_after_renaming(tmp_path, subject, order, names):
    from omd.retrieval import build_answer_context

    expected = _pair(tmp_path, subject, names=names, order=order)
    _write(
        tmp_path, "other.md", "Warehouse inventory",
        f"Scope: warehouse supplies, not {subject}.\n\n"
        f"Do not reuse this note when a question asks about the\n{subject} routine.",
        topic="warehouse supplies",
    )
    result = build_answer_context(
        tmp_path, f"Summarise the {subject} routine in one paragraph using the two primary notes."
    )
    assert {hit.path for hit in result.hits} == _paths(result) == expected
    assert all(block.text.strip() for block in result.blocks)
    assert any("gentle adjustment" in block.text for block in result.blocks)


@pytest.mark.parametrize("order", ["ABCD", "DCBA"])
@pytest.mark.parametrize("metadata", ["all", "anchorless", "none"])
@pytest.mark.parametrize("spelling", ["Summarise", "Summarize"])
def test_weak_flow_source_needs_product_context_not_just_a_repeated_word(tmp_path, order, metadata, spelling):
    from omd.retrieval import build_answer_context

    data = {
        "A": ("rules.md", "Rivet Phase 3 Rules", "rivet automation", "The phase flow fixes the active provider. " * 30),
        "B": ("setup.md", "Rivet Cloud Setup", "rivet automation", "Run the connectivity probe to complete the setup flow."),
        "C": ("release.md", "Rivet Release Assets", "rivet release", "Check archive checksums and the package version."),
        "D": ("river.md", "River Measurements", "river navigation", "The river flow is rapid. " * 80),
    }
    for key in order:
        name, title, topic, body = data[key]
        if metadata == "none" or (metadata == "anchorless" and key == "A"):
            topic = ""
        _write(tmp_path, name, title, body, topic=topic)
    result = build_answer_context(tmp_path, f"{spelling} the phase 3 flow using the two primary notes.")
    assert _paths(result) == {"rules.md", "setup.md"}
    assert any("connectivity probe" in block.text for block in result.blocks)
    assert not any("river flow" in block.text for block in result.blocks)


@pytest.mark.parametrize("described", [False, True])
@pytest.mark.parametrize("anchor_described", [False, True])
def test_one_valid_source_does_not_get_an_unrelated_flow_companion(tmp_path, described, anchor_described):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "rules.md", "Rivet Phase Rules", "The phase flow keeps the active provider fixed.", topic="rivet automation" if anchor_described else "")
    _write(tmp_path, "river.md", "River Measurements", "The river flow is rapid. " * 40, topic="river navigation" if described else "")
    result = build_answer_context(tmp_path, "Summarise the phase flow using both notes.")
    assert _paths(result) == {"rules.md"}


@pytest.mark.parametrize("body", ["", "Inventory counts changed after the annual audit."])
@pytest.mark.parametrize("field", ["topic", "aliases", "tags"])
def test_metadata_alone_cannot_supply_a_second_source_or_body(tmp_path, body, field):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "real.md", "Espresso routine", "The espresso routine starts with a measured dose.", topic="espresso practice")
    _write(tmp_path, "metadata.md", "Inventory log", body, topic="espresso routine Descriptormarker", field=field)
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == {"real.md"}
    assert "Descriptormarker" not in "\n".join(block.text for block in result.blocks)


@pytest.mark.parametrize("field", ["topic", "aliases", "tags"])
def test_descriptors_support_body_sources_without_becoming_evidence(tmp_path, field):
    from omd.retrieval import build_answer_context

    expected = _pair(tmp_path, "espresso", field=field)
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.md")}
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == expected
    assert all("practice" not in block.text and "title:" not in block.text for block in result.blocks)
    assert {p.name: p.read_bytes() for p in tmp_path.glob("*.md")} == before
    assert all(block.source_group == "" for block in result.blocks)


def test_role_fields_do_not_select_sources_or_change_scores(tmp_path):
    from omd.retrieval import build_answer_context

    expected = _pair(tmp_path, "orchid")
    query = "Summarise the orchid routine using both notes."
    _write(tmp_path, "noise.md", "Packaging inventory", "Archive checksums are available.", topic="packaging")
    before = build_answer_context(tmp_path, query)
    for name, role in [("alpha.md", "distractor"), ("omega.md", "primary"), ("noise.md", "primary")]:
        path = tmp_path / name
        path.write_text(path.read_text().replace("---\n#", f"benchmark_role: {role}\n---\n#"), encoding="utf-8")
    after = build_answer_context(tmp_path, query)
    assert _paths(after) == expected
    assert [(b.path, b.text) for b in after.blocks] == [(b.path, b.text) for b in before.blocks]
    assert {h.path: h.score for h in after.hits} == {h.path: h.score for h in before.hits}


@pytest.mark.parametrize("subject", ["espresso", "orchid"])
def test_repeated_captures_do_not_replace_the_real_independent_source(tmp_path, subject):
    from omd._manifest import write_manifest_for_output
    from omd.retrieval import build_answer_context

    for index in range(2):
        path = _write(tmp_path, f"capture-{index}.md", f"{subject.title()} routine", f"The {subject} routine uses preparation stage {index}. " * 30, topic=f"{subject} practice")
        write_manifest_for_output(path, source="https://example.invalid/guide", backend="synthetic", untrusted=True)
    path = _write(tmp_path, "independent.md", "Field observations", f"The {subject} needs a gentle adjustment after observation.", topic=f"{subject} practice")
    write_manifest_for_output(path, source="https://example.invalid/observations", backend="synthetic", untrusted=True)
    result = build_answer_context(tmp_path, f"Summarise the {subject} routine using both notes.", block_limit=2)
    assert len(result.blocks) == 2
    assert "independent.md" in _paths(result)
    assert len({block.source_group for block in result.blocks}) == 2


@pytest.mark.parametrize(
    ("subject", "advice"),
    [("espresso", "Do not overfill the espresso basket."), ("orchid", "Do not overwater orchid roots.")],
)
def test_substantive_negative_advice_remains_positive_evidence(tmp_path, subject, advice):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "guide.md", f"{subject.title()} routine", f"The {subject} routine needs observation.", topic=f"{subject} practice")
    _write(tmp_path, "warning.md", "Field observations", advice, topic=f"{subject} practice")
    result = build_answer_context(tmp_path, f"Summarise the {subject} routine using both notes.")
    assert _paths(result) == {"guide.md", "warning.md"}
    assert any(advice in block.text for block in result.blocks)


def test_scoped_disclaimer_does_not_hide_a_following_real_fact(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "guide.md", "Espresso routine", "The espresso routine needs preparation.", topic="espresso practice")
    fact = "The espresso needs a measured dose."
    _write(tmp_path, "observation.md", "Field observations", "Do not reuse this note for packing records. " + fact, topic="espresso practice")
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == {"guide.md", "observation.md"}
    assert any(fact in block.text for block in result.blocks)


@pytest.mark.parametrize(
    "query",
    [
        "Which note contains espresso temperature, and which note contains orchid watering?",
        "Compare espresso temperature and orchid watering across both notes.",
    ],
)
def test_explicit_parallel_or_cross_topic_comparison_keeps_independent_subjects(tmp_path, query):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "coffee.md", "Espresso temperature", "Espresso temperature changes extraction.", topic="coffee preparation")
    _write(tmp_path, "flower.md", "Orchid watering", "Orchid watering follows root dryness.", topic="plant care")
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"coffee.md", "flower.md"}


@pytest.mark.parametrize("subject", ["espresso", "orchid"])
def test_single_source_queries_keep_the_existing_relative_floor(tmp_path, subject):
    from omd.retrieval import build_answer_context

    _pair(tmp_path, subject)
    result = build_answer_context(tmp_path, f"Explain the {subject} routine.")
    assert _paths(result) == {"alpha.md"}


@pytest.mark.parametrize(
    ("limits", "maximum_sources"),
    [({"candidate_limit": 1}, 1), ({"hit_limit": 1}, 1), ({"block_limit": 1}, 1), ({"max_context_chars": 72}, 2)],
)
def test_source_reservation_respects_small_caller_budgets(tmp_path, limits, maximum_sources):
    from omd.retrieval import build_answer_context

    _pair(tmp_path, "espresso")
    query = "Summarise the espresso routine using both notes."
    first = build_answer_context(tmp_path, query, **limits)
    assert first == build_answer_context(tmp_path, query, **limits)
    assert len(_paths(first)) <= maximum_sources
    assert first.candidate_count <= limits.get("candidate_limit", 24)
    assert len(first.blocks) <= limits.get("block_limit", 8)
    assert sum(len(block.text) for block in first.blocks) <= limits.get("max_context_chars", 14_000)


def test_a_strong_sources_many_chunks_do_not_consume_the_second_source_slot(tmp_path):
    from omd.retrieval import build_answer_context

    body = "\n\n".join(f"## Espresso routine stage {i}\n\nThe espresso routine needs careful preparation at stage {i}." for i in range(32))
    _write(tmp_path, "guide.md", "Espresso routine", body, topic="espresso practice")
    _write(tmp_path, "observation.md", "Field observations", "The espresso needs a gentle adjustment.", topic="espresso practice")
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert result.candidate_count == 24
    assert _paths(result) == {"guide.md", "observation.md"}


def test_shared_single_query_subject_in_titles_needs_no_metadata(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "tips.md", "Beginner tips", "Warm up before starting.")
    _write(tmp_path, "mistakes.md", "Beginner mistakes", "Avoid starting with the hardest task.")
    result = build_answer_context(tmp_path, "Across both beginner notes, which recommendations overlap?")
    assert _paths(result) == {"tips.md", "mistakes.md"}


def test_explicit_hybrid_keeps_a_semantic_only_second_source(tmp_path, monkeypatch):
    from omd import retrieval

    _write(tmp_path, "anchor.md", "Espresso routine", "The espresso routine uses a measured dose.", topic="coffee practice")
    _write(tmp_path, "second.md", "萃取手册", "保持萃取温度稳定。", topic="中文手册")

    def score(notes, _query, _config):
        return {note.path: 0.99 if note.path == "second.md" else 0.0 for note in notes}

    monkeypatch.setattr(retrieval, "_semantic_note_scores", score)
    result = retrieval.build_answer_context(
        tmp_path, "Summarise the espresso routine using both notes.",
        semantic_config=retrieval.SemanticRecallConfig(host="http://127.0.0.1:11434", model="fixture"),
    )
    assert result.retrieval_mode == "hybrid"
    assert _paths(result) == {"anchor.md", "second.md"}
    assert any("保持萃取温度稳定" in block.text for block in result.blocks)


def test_explicit_semantic_failure_keeps_the_existing_sparse_fallback_floor(tmp_path, monkeypatch):
    from omd import retrieval

    _pair(tmp_path, "espresso")

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("synthetic semantic endpoint unavailable")

    monkeypatch.setattr(retrieval, "_semantic_note_scores", unavailable)
    result = retrieval.build_answer_context(
        tmp_path, "Summarise the espresso routine using both notes.",
        semantic_config=retrieval.SemanticRecallConfig(host="http://127.0.0.1:11434", model="fixture"),
    )
    assert result.retrieval_mode == "sparse"
    assert "semantic_recall_unavailable" in result.warnings
    assert _paths(result) == {"alpha.md"}


@pytest.mark.parametrize(
    "body",
    [
        "", "## Espresso routine\n\n### Espresso observations\n",
        "## 1. Equipment\n\n### Parts\n\n### Labels\n",
        "Do not reuse this note for espresso routine questions.",
    ],
)
def test_matching_titles_and_headings_cannot_replace_substantive_body(tmp_path, body):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "real.md", "Espresso routine", "The espresso routine starts with a measured dose.", topic="espresso practice")
    _write(tmp_path, "headings.md", "Espresso routine", body, topic="espresso routine")
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == {"real.md"}


def test_short_chinese_fact_is_not_rejected_by_a_word_count_threshold(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "real.md", "Espresso routine", "The espresso routine starts with a measured dose.", topic="espresso practice")
    _write(tmp_path, "short.md", "Espresso routine", "水温稳定。", topic="espresso practice")
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == {"real.md", "short.md"}
    assert any("水温稳定。" in block.text for block in result.blocks)


def test_nested_action_headings_under_an_enumerated_item_are_substantive(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "guide.md", "Espresso routine", "The espresso routine starts with observation.")
    action = "Make a measured dose before starting extraction"
    _write(tmp_path, "actions.md", "Espresso routine corrections", f"## 1. Preparation\n\n#### {action}\n")
    result = build_answer_context(tmp_path, "Summarise the espresso routine using both notes.")
    assert _paths(result) == {"guide.md", "actions.md"}
    assert any(action in block.text for block in result.blocks)
