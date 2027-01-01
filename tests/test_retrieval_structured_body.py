"""Independent synthetic regressions for structured retrieval body summaries.

These fixtures exercise existing production interfaces without changing the
original17 questions, benchmark notes or default retrieval budgets. Execution
and installed-wheel compatibility results are recorded separately.
"""
from __future__ import annotations

import pytest


FORMATTERS = ("_comparison_overview_text", "_source_digest_text")
STEPS = (
    "Disconnect the calibration lead before opening the instrument case.",
    "Photograph the dial position before removing the control knob.",
    "Place the retaining screws in a labelled tray.",
    "Clean the outer ring with a dry optical brush.",
    "Inspect the reference plate for visible scratches.",
    "Seat the inner washer flat against the reference shoulder.",
    "Align the index mark with the recorded dial position.",
    "Tighten the retaining screws in alternating order.",
    "Check the reference reading after replacing the cover.",
    "Record the final focus setting in the maintenance log.",
)
CORRECTIONS = (
    ("错误一：清洁前不做记录", "先记录磨盘刻度，再拆下可清洗部件。"),
    ("错误二：潮湿零件直接归位", "等全部零件自然干燥后，再逐一装回原位。"),
    ("错误三：保养后不做复检", "复检出粉口并登记保养日期，再恢复日常使用。"),
)


def _summary(formatter, text):
    from omd import retrieval

    lines = text.splitlines()
    headings = retrieval._markdown_heading_positions(lines)
    title = lines[0].removeprefix("# ")
    return getattr(retrieval, formatter)(title, lines, headings)


def _assert_order(text, values):
    positions = [text.index(value) for value in values]
    assert positions == sorted(positions)


def _has_omission_marker(text):
    return any(marker in text.casefold() for marker in ("…", "...", "omitted", "truncated", "省略", "已截断"))


@pytest.mark.parametrize("formatter", FORMATTERS)
@pytest.mark.parametrize("delimiter", (".", ")"))
def test_body_numbered_summary_preserves_all_ten_actions(formatter, delimiter):
    text = "# Instrument calibration\n\n## Calibration procedure\n\n" + "\n".join(
        f"{number}{delimiter} {action}" for number, action in enumerate(STEPS, 1)
    )

    summary = _summary(formatter, text)

    _assert_order(summary, STEPS)
    assert STEPS[-1] in summary  # The tenth action is body evidence, not a heading.
    if formatter == "_source_digest_text":
        assert "Answer category: explicit tips." in summary
        assert "Required coverage: 10 of 10." in summary
        assert "inferred lessons" not in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
def test_uneven_eight_item_list_that_fits_total_budget_is_not_individually_clipped(formatter):
    long_action = (
        "Read the instrument baseline before moving its reference dial. "
        + "Keep the original observation attached to this calibration record. " * 9
        + "Confirm the full baseline entry is legible."
    )
    actions = (
        long_action,
        "Label the second reference lead.",
        "Check the third retaining screw.",
        "Inspect the fourth alignment mark.",
        "Clean the fifth reference window.",
        "Seat the sixth calibration washer.",
        "Record the seventh offset value.",
        "Archive the eighth service entry.",
    )
    numbered_body = "\n".join(f"{number}. {action}" for number, action in enumerate(actions, 1))
    assert 650 <= len(long_action) <= 750
    assert len(numbered_body) < 1200  # Includes every list prefix and newline.
    text = "# Instrument calibration\n\n## Procedure\n\n" + numbered_body

    summary = _summary(formatter, text)

    _assert_order(summary, actions)
    assert not _has_omission_marker(summary)
    if formatter == "_source_digest_text":
        assert "Required coverage: 8 of 8." in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
def test_chinese_parent_mistakes_keep_each_late_child_correction(formatter):
    # Each correction deliberately follows more than the old 180-char snippet.
    background = "这里先描述可复核的器具状态以及错误发生时的观察条件，不把背景当成纠正措施。" * 7
    text = "# 咖啡器具维护常见三个错误\n\n" + "\n\n".join(
        f"## {heading}\n\n{background}\n\n### 更好的做法\n\n{correction}"
        for heading, correction in CORRECTIONS
    )

    summary = _summary(formatter, text)

    ordered_pairs = [value for pair in CORRECTIONS for value in pair]
    _assert_order(summary, ordered_pairs)
    for _heading, correction in CORRECTIONS:
        assert summary.count(correction) == 1
    if formatter == "_source_digest_text":
        assert "Answer category: inferred lessons." in summary
        assert "Required coverage: 3 of 3." in summary
        assert "explicit tips" not in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
@pytest.mark.parametrize("fence", ("```", "~~~"))
def test_fenced_counters_and_nested_lists_do_not_create_extra_top_level_units(formatter, fence):
    first = "Measure the reference signal before adjusting the instrument."
    child = "Keep the shielded lead attached during the reference reading."
    second = "Adjust the offset only after the reference signal is stable."
    third = "Store the signed calibration record beside the instrument."
    text = f"""# Three instrument checks

## Procedure

1. {first}
   - {child}
   1) Repeat the reference reading without changing the dial.

{fence}text
99. FAKE_CODE_STEP is an example counter, not an instruction.
## 100. FAKE_CODE_HEADING
{fence}

2. {second}
3. {third}

## Supplier navigation

Browse the instrument catalogue for unrelated display stands.
"""

    summary = _summary(formatter, text)

    _assert_order(summary, (first, child, second, third))
    assert "FAKE_CODE_STEP" not in summary
    assert "FAKE_CODE_HEADING" not in summary
    if formatter == "_source_digest_text":
        assert "Required coverage: 3 of 3." in summary
        assert "Required coverage: 4 of 4." not in summary
        assert "Required coverage: 100 of 100." not in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
def test_h1_body_list_stops_before_unrelated_h2_supplier_section(formatter):
    first = "Disconnect the service lead before opening the instrument case."
    second = "Record the stable reference reading in the service log."
    text = ("# Instrument service\n\n"
            f"1. {first}\n2. {second}\n\n"
            "## Supplier catalogue\n\nSUPPLIER_ONLY_MARKER: Browse unrelated display stands.\n")

    summary = _summary(formatter, text)

    _assert_order(summary, (first, second))
    assert "Supplier catalogue" not in summary
    assert "SUPPLIER_ONLY_MARKER" not in summary
    if formatter == "_source_digest_text":
        assert "Required coverage: 2 of 2." in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
def test_pre_heading_body_list_stops_at_next_h1_or_h2(formatter):
    from omd import retrieval

    first = "Photograph the reference dial before removing its control knob."
    second = "Keep the retaining screws together in a labelled service tray."
    for heading_prefix in ("#", "##"):
        text = (f"1. {first}\n2. {second}\n\n"
                f"{heading_prefix} Unrelated supplier section\n\n"
                "PREHEADING_SUPPLIER_MARKER: Order unrelated display cartons.\n")
        lines = text.splitlines()
        summary = getattr(retrieval, formatter)(
            "Instrument service", lines, retrieval._markdown_heading_positions(lines)
        )

        _assert_order(summary, (first, second))
        assert "Unrelated supplier section" not in summary
        assert "PREHEADING_SUPPLIER_MARKER" not in summary
        if formatter == "_source_digest_text":
            assert "Required coverage: 2 of 2." in summary


@pytest.mark.parametrize("formatter", FORMATTERS)
def test_long_unit_is_complete_or_explicitly_omitted_within_the_existing_bound(formatter):
    from omd.retrieval import _bounded_answer_text

    start = "Open the calibration record before altering the reference setting."
    finish = "Verify the signed readback after the final adjustment."
    background = "The observation log records a stable intermediate value. " * 90
    text = ("# Instrument calibration\n\n## Procedure\n\n"
            f"1. {start} {background}{finish}\n"
            "2. Keep the completed record with the instrument.\n")

    summary = _summary(formatter, text)
    bounded = _bounded_answer_text(summary, focus=0, limit=600, terms=["calibration"])

    assert bounded and len(bounded) <= 600
    if not (start in bounded and finish in bounded):
        assert _has_omission_marker(bounded), "Silent snippet loss must not imply complete unit coverage."
    assert "Replace the instrument without inspection" not in bounded


def test_public_context_preserves_short_tenth_body_item_at_default_budgets(tmp_path):
    from omd.retrieval import build_answer_context

    note = "# Instrument calibration\n\n## Calibration procedure\n\n" + "\n".join(
        f"{number}. {action}" for number, action in enumerate(STEPS, 1)
    )
    (tmp_path / "instrument.md").write_text(note, encoding="utf-8")

    context = build_answer_context(tmp_path, "List all explicit instrument calibration steps once.")

    assert {block.path for block in context.blocks} == {"instrument.md"}
    assert len(context.blocks) <= 8
    assert sum(len(block.text) for block in context.blocks) <= 14_000
    combined = "\n".join(block.text for block in context.blocks)
    for action in STEPS:
        assert action in combined


def test_small_public_budget_never_borrows_another_source_body(tmp_path):
    from omd.retrieval import build_answer_context

    own = "INSTRUMENT_ONLY_READBACK: Record the reference reading beside the dial."
    other = "DISPLAY_ONLY_PACKING: Count the cartons before the display shipment."
    (tmp_path / "instrument.md").write_text(
        "# Instrument calibration\n\n## Procedure\n\n1. " + own + "\n2. " + "Inspect the lead. " * 200 + "\n",
        encoding="utf-8",
    )
    (tmp_path / "display.md").write_text(
        "# Instrument display packing\n\n## Procedure\n\n1. " + other + "\n", encoding="utf-8"
    )

    context = build_answer_context(tmp_path, "Summarise the instrument calibration procedure.", max_context_chars=650)

    assert sum(len(block.text) for block in context.blocks) <= 650
    assert context.blocks
    for block in context.blocks:
        if block.path == "instrument.md":
            assert other not in block.text
        elif block.path == "display.md":
            assert own not in block.text
        else:
            pytest.fail("Evidence originated outside the two synthetic input notes.")
