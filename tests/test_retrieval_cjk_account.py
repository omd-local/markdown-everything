"""Independent synthetic holdouts for Chinese and account evidence retrieval.

These cases use the actual local retrieval API, no model or translation service.
Original benchmark questions, filenames, titles, and locked inputs are not used.
"""
from __future__ import annotations

import pytest


def _write(root, name, body, *, title="Field record", topic=""):
    metadata = f"title: {title}\n"
    if topic:
        metadata += f"topic: {topic}\n"
    (root / name).write_text(
        f"---\n{metadata}---\n# {title}\n\n{body}\n", encoding="utf-8"
    )


def _paths(context):
    return {block.path for block in context.blocks}


def _body(context, path):
    return "\n".join(block.text for block in context.blocks if block.path == path)


@pytest.mark.parametrize(
    "query",
    [
        "兰花",
        "兰花新手需要注意哪些问题？",
        "这些兰花笔记给新手哪些建议？",
        "兰花新手常见的错误是什么？",
    ],
)
def test_natural_chinese_questions_recall_original_body_under_generic_names(tmp_path, query):
    from omd.retrieval import build_answer_context

    fact = "兰花根部需要通风，浇水前先检查树皮是否干燥。"
    _write(tmp_path, "record-z.md", fact)
    _write(tmp_path, "record-a.md", "仓库装箱前需要检查封条和木托盘。")
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"record-z.md"}
    assert fact in _body(result, "record-z.md")


def test_two_character_literal_is_not_reconstructed_from_isolated_characters(tmp_path):
    from omd.retrieval import build_answer_context

    fact = "北门的访客凭证放在蓝色柜内。"
    _write(tmp_path, "z.md", fact)
    _write(tmp_path, "a.md", "北侧的仓库只存放木料。")
    _write(tmp_path, "b.md", "门框需要重新刷漆。")
    result = build_answer_context(tmp_path, "北门")
    assert _paths(result) == {"z.md"}
    assert fact in _body(result, "z.md")


@pytest.mark.parametrize("query", ["灯", "桥"])
def test_unrelated_single_character_does_not_expand_into_arbitrary_cjk_evidence(tmp_path, query):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "entry.md", "北门的访客凭证放在蓝色柜内。")
    assert build_answer_context(tmp_path, query).blocks == ()


@pytest.mark.parametrize("query", ["兰花 EC sensor", "兰花的 EC sensor 应如何校准？"])
def test_mixed_chinese_ascii_topic_keeps_body_evidence(tmp_path, query):
    from omd.retrieval import build_answer_context

    fact = "兰花的 EC sensor 使用低浓度校准液，读数稳定后才记录。"
    _write(tmp_path, "measure.md", fact)
    _write(tmp_path, "packing.md", "包装工位只记录纸箱宽度和封箱时间。")
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"measure.md"}
    assert fact in _body(result, "measure.md")


def test_long_mixed_query_term_expansion_is_deterministic_and_bounded():
    from omd.retrieval import _answer_query_terms

    query = " ".join(
        ["北门", "南门", "东门", "西门", "兰花", "树皮", "浇水", "通风"] * 30
        + [f"instrument{index}" for index in range(40)]
    )
    terms = _answer_query_terms(query)
    assert 0 < len(terms) <= 16
    assert len(terms) == len(set(terms))
    assert terms == _answer_query_terms(query)
    assert all(term.isascii() or len(term) >= 2 for term in terms)


@pytest.mark.parametrize(
    "text",
    [
        "北门旁的灯已经熄灭，通行记录留在另一本册子。",
        "通行安排另行通知，北门旁只展示旧地图。",
    ],
)
def test_scattered_or_reversed_chinese_cues_are_not_a_contiguous_phrase(text):
    from omd.retrieval import _answer_tokens, _contains_token_phrase

    phrase = ("北门", "通行")
    assert not _contains_token_phrase(_answer_tokens(text, list(phrase)), phrase)


def test_genuinely_adjacent_chinese_tokens_can_match_a_phrase():
    from omd.retrieval import _answer_tokens, _contains_token_phrase

    phrase = ("北门", "通行")
    assert _contains_token_phrase(_answer_tokens("北门 通行", list(phrase)), phrase)


_ACCOUNT_FACTS = (
    "共用通行密码会让工坊成员无法分辨是谁登录。",
    "为每位成员创建独立口令，并存入受控密码库。",
    "在公共终端保存恢复码会让下一个使用者接管账号。",
    "把恢复码保存在离线信封内，离开终端时退出会话。",
    "批准没有发起的 MFA 请求会把工坊预约权限交给陌生人。",
    "拒绝陌生 MFA 请求，并向值班管理员报告时间。",
)


def _account_corpus(root, names, order):
    account, equipment = names
    facts = _ACCOUNT_FACTS
    records = {
        "A": (
            account,
            "## 错误一：共用口令\n\n" + facts[0] + "\n\n### 更好的做法\n\n" + facts[1]
            + "\n\n## 错误二：公开恢复码\n\n" + facts[2] + "\n\n### 更好的做法\n\n" + facts[3]
            + "\n\n## 错误三：陌生验证请求\n\n" + facts[4] + "\n\n### 更好的做法\n\n" + facts[5]
            + "\n\n## English recap\n\n"
            "Studio booking account safety has three unsafe practices: shared passphrases, "
            "exposed recovery codes, and unsolicited MFA approvals. Safer actions use individual "
            "credentials, offline recovery storage, and denied unexpected authentication requests.",
            "Access observations",
            "studio booking account safety",
        ),
        "B": (
            equipment,
            "This is not a studio booking account safety guide and contains no problem-remedy "
            "pairs for authentication safety. It only documents tripod height and lens cleaning.\n\n"
            "## Three equipment checks\n\nAdjust tripod legs, inspect a lens cap, and clean a handle.",
            "Equipment inventory",
            "studio equipment",
        ),
        "C": (
            "formatting.md",
            "Chinese and English labels are printed in three separate problem-remedy pairs "
            "on the packaging template. The template records ink alignment only.",
            "Print template",
            "packaging layout",
        ),
    }
    for key in order:
        name, body, title, topic = records[key]
        _write(root, name, body, title=title, topic=topic)
    return account


@pytest.mark.parametrize(
    "query",
    [
        "List three unsafe practices and safer actions for studio booking account safety.",
        "For studio booking account safety, give three separate problem-remedy pairs. "
        "Write each problem in Chinese and each remedy in English.",
    ],
)
@pytest.mark.parametrize(
    ("names", "order"),
    [(('record-z.md', 'record-a.md'), "ABC"), (('renamed-b.md', 'renamed-y.md'), "CBA")],
)
def test_account_subject_beats_equipment_and_formatting_disclaimers_with_all_original_pairs(
    tmp_path, query, names, order
):
    from omd.retrieval import build_answer_context

    account = _account_corpus(tmp_path, names, order)
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {account}
    evidence = _body(result, account)
    for fact in _ACCOUNT_FACTS:
        assert fact in evidence


@pytest.mark.parametrize(
    ("query", "required"),
    [
        ('Find the literal "in English" label.', {"english"}),
        ('Find the literal "Chinese English" heading.', {"chinese", "english"}),
        ('Find the literal "three pairs" notation.', {"three", "pair"}),
    ],
)
def test_quoted_language_and_format_words_remain_genuine_search_topics(query, required):
    from omd.retrieval import _answer_query_terms

    assert required <= set(_answer_query_terms(query))


def test_language_words_can_describe_the_actual_subject_instead_of_an_output_instruction(tmp_path):
    from omd.retrieval import build_answer_context

    fact = "Chinese and English phonetics use different syllable timing in this pronunciation exercise."
    _write(tmp_path, "language.md", fact)
    _write(tmp_path, "metal.md", "The lathe requires a clean guard before use.")
    result = build_answer_context(tmp_path, "Explain Chinese and English phonetics.")
    assert _paths(result) == {"language.md"}
    assert fact in _body(result, "language.md")


@pytest.mark.parametrize("query", ["MFA account access", 'Explain the "MFA" account access rule in three sentences.'])
def test_numeric_output_request_does_not_erase_actual_ascii_security_subject(tmp_path, query):
    from omd.retrieval import build_answer_context

    fact = "MFA account access requires a registered token before the booking console opens."
    _write(tmp_path, "access.md", fact)
    _write(tmp_path, "layout.md", "Three sentences and three pairs are examples of label layout.")
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"access.md"}
    assert fact in _body(result, "access.md")


@pytest.mark.parametrize(
    "disclaimer",
    [
        "This is not a kiln firing safety guide and contains no kiln firing corrective actions.",
        "This page does not cover kiln firing mistakes or kiln firing safety advice.",
        "No information about kiln firing risks or kiln firing remedies appears in this inventory.",
    ],
)
def test_scope_disclaimer_cannot_replace_real_negative_advice(tmp_path, disclaimer):
    from omd.retrieval import build_answer_context

    warning = "Do not open the kiln while the chamber is hot."
    remedy = "For kiln firing safety, wait until the chamber is cool before unloading."
    _write(tmp_path, "real.md", warning + "\n\n" + remedy)
    _write(tmp_path, "noise.md", disclaimer + "\n\nThe inventory counts packing labels only.")
    result = build_answer_context(tmp_path, "List kiln firing safety risks and corrective actions.")
    assert _paths(result) == {"real.md"}
    evidence = _body(result, "real.md")
    assert warning in evidence and remedy in evidence


def test_scope_disclaimer_does_not_hide_a_following_independent_fact(tmp_path):
    from omd.retrieval import build_answer_context

    fact = "The kiln firing schedule reserves a full cooling period before unloading."
    _write(tmp_path, "log.md", "This is not an account recovery guide. " + fact)
    result = build_answer_context(tmp_path, "Explain the kiln firing schedule.")
    assert _paths(result) == {"log.md"}
    assert fact in _body(result, "log.md")


@pytest.mark.parametrize("body", ["", "The inventory counts packing labels only."])
def test_account_metadata_without_subject_body_cannot_supply_evidence(tmp_path, body):
    from omd.retrieval import build_answer_context

    fact = "Studio booking account access uses a separate credential for each member."
    _write(tmp_path, "real.md", fact, topic="studio booking account access")
    _write(tmp_path, "metadata.md", body, topic="studio booking account access")
    result = build_answer_context(tmp_path, "Summarise studio booking account access using both notes.")
    assert _paths(result) == {"real.md"}
    assert fact in _body(result, "real.md")


def test_default_chinese_retrieval_stays_sparse_without_semantic_calls(tmp_path, monkeypatch):
    import omd.retrieval as retrieval

    def forbidden(*_args, **_kwargs):
        raise AssertionError("default sparse retrieval attempted semantic scoring")

    monkeypatch.setattr(retrieval, "_semantic_note_scores", forbidden)
    monkeypatch.setattr(retrieval, "_semantic_candidate_scores", forbidden)
    fact = "兰花根部需要通风，浇水前先检查树皮是否干燥。"
    _write(tmp_path, "entry.md", fact)
    result = retrieval.build_answer_context(tmp_path, "兰花新手需要哪些建议？")
    assert result.retrieval_mode == "sparse"
    assert result.warnings == ()
    assert fact in _body(result, "entry.md")


def test_sparse_chinese_query_does_not_claim_translation_without_any_lexical_cue(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "storage.md", "Keep kale seeds cool and dry in a sealed envelope.")
    result = build_answer_context(tmp_path, "这些羽衣甘蓝种子如何储存？")
    assert result.retrieval_mode == "sparse"
    assert result.blocks == ()


def test_chinese_expansion_preserves_default_candidate_block_and_character_budgets(tmp_path):
    from omd.retrieval import build_answer_context

    for index in range(12):
        _write(
            tmp_path, f"entry-{index}.md",
            f"## 观察 {index}\n\n" + (f"兰花根部观察记录 {index} 要求通风后再浇水。\n" * 100),
        )
    result = build_answer_context(tmp_path, "兰花根部有哪些观察建议？")
    assert result.blocks
    assert result.candidate_count <= 24
    assert len(result.hits) <= 8
    assert len(result.blocks) <= 8
    assert sum(len(block.text) for block in result.blocks) <= 14_000


@pytest.mark.parametrize(
    ("warning", "query"),
    [
        ("Do not reuse passwords across workshop accounts.", "Workshop account password safety advice."),
        ("Never approve unexpected MFA requests for the workshop account.", "Workshop account MFA safety advice."),
        ("Do not overwater orchid roots.", "Orchid root watering advice."),
    ],
)
def test_substantive_prohibitions_remain_original_body_evidence(tmp_path, warning, query):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "warning.md", warning)
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"warning.md"}
    assert warning in _body(result, "warning.md")


def test_single_source_metadata_match_cannot_turn_unrelated_body_into_evidence(tmp_path):
    from omd.retrieval import build_answer_context

    _write(
        tmp_path, "metadata-only.md", "The packing inventory records cardboard widths only.",
        topic="cedar account access",
    )
    result = build_answer_context(tmp_path, "Explain cedar account access.")
    assert result.blocks == ()
    assert result.hits == ()


def test_valid_markdown_without_blank_lines_preserves_mistakes_and_fixes(tmp_path):
    from omd.retrieval import build_answer_context

    facts = (
        "Unsafe account practice is reusing passwords.",
        "Use unique account passwords.",
        "Unsafe account practice is approving unsolicited MFA.",
        "Deny unrequested MFA prompts.",
    )
    _write(
        tmp_path, "compact.md",
        "## Mistake 1\n" + facts[0] + "\n### Fix\n" + facts[1]
        + "\n## Mistake 2\n" + facts[2] + "\n### Fix\n" + facts[3],
        title="Account safety", topic="account safety",
    )
    result = build_answer_context(tmp_path, "List account safety mistakes and fixes.")
    assert _paths(result) == {"compact.md"}
    evidence = _body(result, "compact.md")
    for fact in facts:
        assert fact in evidence


def test_quoted_account_subject_still_requires_all_original_pairs(tmp_path):
    from omd.retrieval import build_answer_context

    account = _account_corpus(tmp_path, ("access-z.md", "equipment-a.md"), "BCA")
    result = build_answer_context(
        tmp_path,
        'Review notes about "studio booking account safety". Present three problem-remedy pairs. '
        "Write each problem in Chinese and each remedy in English.",
    )
    assert _paths(result) == {account}
    evidence = _body(result, account)
    for fact in _ACCOUNT_FACTS:
        assert fact in evidence


def test_explicit_single_character_literal_keeps_its_exact_body_token(tmp_path):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "literal.md", "光")
    _write(tmp_path, "other.md", "北门的访客凭证放在蓝色柜内。")
    result = build_answer_context(tmp_path, "光")
    assert _paths(result) == {"literal.md"}
    assert "光" in _body(result, "literal.md").splitlines()


def test_quoted_account_subject_without_about_keeps_original_pairs(tmp_path):
    from omd.retrieval import build_answer_context

    account = _account_corpus(tmp_path, ("log-z.md", "inventory-a.md"), "CBA")
    result = build_answer_context(
        tmp_path, 'Review "studio booking account safety". Present three problem-remedy pairs.'
    )
    assert _paths(result) == {account}
    evidence = _body(result, account)
    for fact in _ACCOUNT_FACTS:
        assert fact in evidence


def test_leading_citation_instruction_does_not_erase_substantive_pair_evidence(tmp_path):
    from omd.retrieval import build_answer_context

    risk = "Opening a hot kiln exposes the operator to heat."
    fix = "Wait for the kiln chamber to cool before unloading."
    _write(
        tmp_path, "firing.md", "## Mistake 1\n" + risk + "\n### Fix\n" + fix,
        title="Kiln firing", topic="kiln firing safety",
    )
    result = build_answer_context(
        tmp_path, "With a citation for each pair, list mistakes and fixes about kiln firing."
    )
    assert _paths(result) == {"firing.md"}
    evidence = _body(result, "firing.md")
    assert risk in evidence and fix in evidence


def test_pair_shaped_unrelated_body_is_not_evidence_for_metadata_subject(tmp_path):
    from omd.retrieval import build_answer_context

    _write(
        tmp_path, "bicycle.md",
        "Bicycle practice improves balance. Common mistakes include loose spokes. "
        "Fix the wheels before riding.",
        topic="account safety",
    )
    result = build_answer_context(tmp_path, "List mistakes and fixes for account safety.")
    assert result.blocks == ()
    assert result.hits == ()


@pytest.mark.parametrize(
    ("query", "fact"),
    [
        (
            "热应力有哪些风险？",
            "热应力发生时先把操作员移至阴凉处，并补充饮水。",
        ),
        (
            "给药有哪些风险？",
            "给药前核对本次剂量与记录，发现重复剂量时暂停并联系值班药师。",
        ),
    ],
)
def test_natural_chinese_risk_questions_keep_the_actual_topic_body(tmp_path, query, fact):
    from omd.retrieval import build_answer_context

    _write(tmp_path, "procedure-z.md", fact)
    _write(
        tmp_path, "warehouse-a.md",
        "仓库风险要检查松动货架，巡检员发现问题后隔离通道。",
    )
    result = build_answer_context(tmp_path, query)
    assert _paths(result) == {"procedure-z.md"}
    assert fact in _body(result, "procedure-z.md")


def _chinese_advice_corpus(root, names, order, *, include_weak=True):
    strong, weak = names
    first_fact = "兰花浇水前先检查树皮的干燥程度。"
    second_fact = "兰花根部需要通风，花盆底部不能积水。"
    records = {
        "A": (strong, first_fact, "兰花观察"),
        "B": (weak, second_fact, "Airflow log"),
        "C": ("noise.md", "## 兰花护理\n\n木托盘需要更换断裂的垫块。", "兰花归档"),
    }
    for key in order:
        if key == "B" and not include_weak:
            continue
        name, body, title = records[key]
        _write(root, name, body, title=title, topic="兰花护理")
    return first_fact, second_fact


@pytest.mark.parametrize(
    ("names", "order"),
    [(('strong-z.md', 'weak-a.md'), "ABC"), (('renamed-b.md', 'renamed-y.md'), "CBA")],
)
def test_natural_chinese_advice_question_keeps_two_real_bodies_after_renaming(tmp_path, names, order):
    from omd.retrieval import build_answer_context

    first_fact, second_fact = _chinese_advice_corpus(tmp_path, names, order)
    result = build_answer_context(tmp_path, "这些兰花笔记给新手哪些建议？")
    assert _paths(result) == set(names)
    assert first_fact in _body(result, names[0])
    assert second_fact in _body(result, names[1])


def test_natural_chinese_advice_question_does_not_invent_a_second_body_source(tmp_path):
    from omd.retrieval import build_answer_context

    names = ("real.md", "absent.md")
    first_fact, _ = _chinese_advice_corpus(tmp_path, names, "CAB", include_weak=False)
    result = build_answer_context(tmp_path, "这些兰花笔记给新手哪些建议？")
    assert _paths(result) == {"real.md"}
    assert first_fact in _body(result, "real.md")


def test_explicit_multi_source_intent_keeps_real_english_body_without_chinese_cue(tmp_path):
    from omd.retrieval import build_answer_context

    first_fact = "兰花根部需要通风。 Orchid care starts with inspecting the bark."
    second_fact = "Orchid care needs a drying interval before the next watering."
    _write(
        tmp_path, "a-observation.md", first_fact + "\n\n" + first_fact,
        title="兰花 Orchid observations", topic="orchid care",
    )
    _write(
        tmp_path, "z-airflow.md", second_fact,
        title="兰花 Orchid airflow log", topic="orchid care",
    )
    result = build_answer_context(
        tmp_path, "Summarise orchid care using both notes，结合这些兰花笔记。"
    )
    assert _paths(result) == {"a-observation.md", "z-airflow.md"}
    assert first_fact in _body(result, "a-observation.md")
    assert second_fact in _body(result, "z-airflow.md")
