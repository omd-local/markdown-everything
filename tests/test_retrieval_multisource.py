"""General regressions for lexical and explicit-source query handling."""
from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("plural", "singular"),
    [
        ("tomatoes", "tomato"),
        ("potatoes", "potato"),
        ("heroes", "hero"),
        ("echoes", "echo"),
        ("vetoes", "veto"),
        ("volcanoes", "volcano"),
        ("torpedoes", "torpedo"),
        ("zeroes", "zero"),
    ],
)
def test_answer_terms_match_common_o_es_plurals(plural, singular):
    from omd.retrieval import _answer_query_terms, _answer_token

    assert _answer_token(plural) == singular
    assert _answer_token(singular) == singular
    assert _answer_query_terms(plural.upper()) == [singular]


@pytest.mark.parametrize(
    ("plural", "singular"),
    [
        ("shoes", "shoe"),
        ("toes", "toe"),
        ("canoes", "canoe"),
        ("oboes", "oboe"),
        ("foes", "foe"),
        ("woes", "woe"),
        ("aloes", "aloe"),
    ],
)
def test_answer_terms_do_not_strip_e_from_e_ending_nouns(plural, singular):
    from omd.retrieval import _answer_query_terms, _answer_token

    assert _answer_token(plural) == singular
    assert _answer_query_terms(plural) == [singular]


def test_public_context_matches_plural_bodies_without_inventing_text(tmp_path):
    from omd.retrieval import build_answer_context

    forms = [
        ("tomato", "tomatoes"),
        ("potato", "potatoes"),
        ("hero", "heroes"),
        ("shoe", "shoes"),
        ("toe", "toes"),
        ("canoe", "canoes"),
    ]
    for index, (_singular, plural) in enumerate(forms):
        (tmp_path / f"record-{index}.md").write_text(
            f"# Field record\n\nThe observed items are {plural}.\n", encoding="utf-8"
        )
    for index, malformed in enumerate(["tomatoe", "potatoe", "heroe", "sho", "cano"]):
        (tmp_path / f"other-{index}.md").write_text(
            f"# Other field record\n\nThe recorded label is {malformed}.\n", encoding="utf-8"
        )

    for index, (singular, plural) in enumerate(forms):
        context = build_answer_context(tmp_path, singular)
        expected = f"record-{index}.md"
        assert {hit.path for hit in context.hits} == {expected}
        assert {block.path for block in context.blocks} == {expected}
        assert all(block.text.strip() and plural in block.text for block in context.blocks)


@pytest.mark.parametrize(
    ("query", "multiple", "exactly_two"),
    [
        ("Summarise deployment checks using only the two primary notes.", True, True),
        ("Compare both deployment notes.", True, True),
        ("Which note lists espresso tips, and which note lists extraction mistakes?", True, True),
        ("Which note covers grinding, and which note covers temperature, and which note covers cleaning?", True, False),
        ("Which note describes extraction mistakes?", False, False),
        ('Find the literal "which note covers grinding, and which note covers temperature" in the guide.', False, False),
        ("Find the literal `which note covers grinding, and which note covers temperature` in the guide.", False, False),
        ("Find the literal 'which note covers grinding, and which note covers temperature' in the guide.", False, False),
        ("Which note-taking method works, and which note-taking app supports it?", False, False),
        ("How should a primary key be indexed?", False, False),
        ('Find "two primary notes" as a literal phrase in the guide.', False, False),
        ("Find `both` as a literal word in the guide.", False, False),
        ("查找字面短语 '两篇'。", False, False),
        ('Across the deployment notes, find "two primary notes" as a literal phrase.', True, False),
        ("Using two primary notes, find the literal word `both`.", True, True),
        ("结合两篇部署笔记解释短语 '两篇'。", True, True),
        ("结合这两篇部署笔记说明检查步骤。", True, True),
        ("Across the deployment notes, what changes?", True, False),
    ],
)
def test_explicit_source_scope_is_consistent(query, multiple, exactly_two):
    from omd.retrieval import _is_multi_source_query, _is_two_source_query

    assert _is_multi_source_query(query) is multiple
    assert _is_two_source_query(query) is exactly_two
    if exactly_two:
        assert _is_multi_source_query(query)


@pytest.mark.parametrize(
    "query",
    [
        "Summarise deployment flow in one paragraph, using only the two primary notes.",
        "Summarise deployment flow as a single short paragraph, based on both original sources.",
        "Summarise deployment flow in two concise sentences, using both main notes.",
    ],
)
def test_output_format_and_source_scope_do_not_become_search_topics(query):
    from omd.retrieval import _answer_query_terms

    assert _answer_query_terms(query) == ["deployment", "flow"]


@pytest.mark.parametrize(
    ("query", "required_terms"),
    [
        ("Explain primary key constraints using indexes only.", {"primary", "key", "constraint", "using", "only"}),
        ("Which paragraph describes the primary key?", {"paragraph", "primary", "key"}),
        ('Find "in one paragraph" in the primary key notes.', {"one", "paragraph", "primary", "key"}),
        ("Find `using only the two primary notes` in the audit record.", {"using", "only", "primary", "audit", "record"}),
    ],
)
def test_business_words_and_quoted_literal_directives_remain_searchable(query, required_terms):
    from omd.retrieval import _answer_query_terms

    assert required_terms <= set(_answer_query_terms(query))
