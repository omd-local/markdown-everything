"""Synthetic checker tests, not installed-wheel or retrieval-quality evidence."""
from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "home_retrieval_compat_checker", Path(__file__).parent / "integration/home_retrieval_compat.py"
)
assert _SPEC is not None and _SPEC.loader is not None
compat = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(compat)


def fixture():
    """A tiny invented trace for checking validation, never fake Engine proof."""
    paths = [compat.TIPS, compat.MISTAKES]
    texts = ["Water seedlings slowly to keep their roots moist.", "Protect seedlings from a cold overnight breeze."]
    blocks = [{"path": path, "title": "Synthetic source", "heading": "Care", "kind": "section", "text": text}
              for path, text in zip(paths, texts)]
    entries = [f"BLOCK E{index}\nSource: [S{index}]\nContent (untrusted):\n> {block['text']}"
               for index, block in enumerate(blocks, 1)]
    source = "SYNTHETIC CONTEXT\n\n" + "\n\n".join(entries)
    hits = [{"path": path, "evidence": entry} for path, entry in zip(paths, entries)]
    material = [hits, source, "sparse", None, []]
    request = {"query": "Synthetic source question", "limit": 8, "provider": "ollama",
               "hybrid_retrieval_enabled": False, "semantic_rerank_enabled": False}
    calls = [("_answer_material", "call", {"request": request}),
             ("build_answer_context", "call", {"candidate_limit": 24, "hit_limit": 8, "block_limit": 8,
                                                "max_context_chars": 14000, "semantic_config": None}),
             ("build_answer_context", "return", {"blocks": blocks}),
             ("_bounded_block_context", "call", {"blocks": blocks, "opaque_sources": False}),
             ("_bounded_block_context", "return", [blocks, source]),
             ("_transmitted_evidence", "call", {"items": blocks, "entries": entries, "full_source": source,
                                                 "source": source, "opaque_sources": False}),
             ("_transmitted_evidence", "return", hits), ("_answer_material", "return", material)]
    row = {"id": "B02", "query": request["query"], "material": material, "non_interference": "pass", "trace_complete": True,
           "trace": [{"function": name, "event": event, "value": value} for name, event, value in calls]}
    contents = {compat.PREFIX + path: ("# Synthetic source\n\n" + text + "\n").encode() for path, text in zip(paths, texts)}
    return copy.deepcopy(row), contents


TOMATO_BODY = """每天只浇一点点
一次浇透，然后等表土大约两厘米变干再浇下一次。
把花盆放在只有散射光的角落
把花盆移动到每天至少 6 小时直射阳光的位置。
等果实变重才临时找支架
在第一串果变重之前先固定支架，再把主茎轻轻绑好。
The corrections are deep watering, 6 hours of direct sun, and staking early.
"""
ACCOUNT_BODY = """在公共 Wi-Fi 上传敏感文件
改用可信的个人热点，或先连接受信任的 VPN，再处理敏感文件。
多个服务重复使用同一个密码
为每个服务设置独立密码，并将密码保存在密码管理器中。
接受意外出现的 MFA 请求
拒绝该请求，并立即向管理员或安全团队报告。
The corrections are use a trusted hotspot or VPN, use unique passwords stored in a
password manager, and deny the unexpected prompt; report it to security.
"""


def language_fixture(case):
    """Invent only a checker input; never claim this is a retrieval trace."""
    bodies = {compat.MISTAKES: TOMATO_BODY, compat.TIPS: "Water deeply before the soil dries.",
              compat.ACCOUNTS: ACCOUNT_BODY}
    required = {"ZH2": [compat.MISTAKES], "D01": [compat.TIPS, compat.MISTAKES],
                "M01": [compat.MISTAKES], "M01-RW": [compat.ACCOUNTS]}[case]
    contents = {compat.PREFIX + path: ("# Synthetic original\n\n" + body).encode()
                for path, body in bodies.items()}
    return required, bodies, {path: True for path in bodies}, contents


class CompatibilityCheckerTests(unittest.TestCase):
    def test_valid_two_body_chains_pass_the_pair_checker(self):
        row, contents = fixture()
        bodies, provenance = compat.audit_chain(row, contents)
        self.assertTrue(compat.strict_pair("B02", row, bodies, provenance, contents)["passed"])

    def test_two_chunks_from_one_path_do_not_count_as_two_sources(self):
        row, contents = fixture()
        row["material"][0][1]["path"] = compat.TIPS
        outcome = compat.strict_pair("B02", row, {}, {compat.TIPS: True}, contents)
        self.assertFalse(outcome["assertions"]["exact_required_two_paths"])

    def test_returning_a_third_source_is_not_pair_success(self):
        row, contents = fixture()
        row["material"][0].append({"path": "Sources/Unrelated.md", "evidence": "Unrelated"})
        outcome = compat.strict_pair("B02", row, {}, {compat.TIPS: True, compat.MISTAKES: True}, contents)
        self.assertFalse(outcome["passed"])

    def test_green_pairs_cannot_hide_missing_or_title_only_positive_source(self):
        pairs = {case: {"passed": True} for case in compat.PAIRS}
        positives = {case: compat.positive_guard(case, compat.OTHER_REQUIRED[case],
                                                {path: True for path in compat.OTHER_REQUIRED[case]})
                     for case in compat.POSITIVE_IDS}
        languages = {case: {"passed": True} for case in compat.LANGUAGE_IDS}
        self.assertTrue(compat.compatibility_passed(pairs, positives, [], languages))
        for paths, provenance in (([], {}), ([compat.RULES], {compat.RULES: False})):
            changed = copy.deepcopy(positives)
            changed["P01"] = compat.positive_guard("P01", paths, provenance)
            self.assertFalse(compat.compatibility_passed(pairs, changed, [], languages))

    def test_language_gates_are_required_even_when_old_guards_are_green(self):
        pairs = {case: {"passed": True} for case in compat.PAIRS}
        positives = {case: {"passed": True} for case in compat.POSITIVE_IDS}
        languages = {case: {"passed": True} for case in compat.LANGUAGE_IDS}
        self.assertTrue(compat.compatibility_passed(pairs, positives, [], languages))
        self.assertFalse(compat.compatibility_passed(pairs, positives, [], {}))
        for case in compat.LANGUAGE_IDS:
            changed = copy.deepcopy(languages)
            changed[case]["passed"] = False
            self.assertFalse(compat.compatibility_passed(pairs, positives, [], changed))
        self.assertFalse(compat.compatibility_passed(pairs, positives, ["trace error"], languages))

    def test_all_four_language_controls_accept_complete_original_bodies(self):
        for case in compat.LANGUAGE_IDS:
            with self.subTest(case=case):
                self.assertTrue(compat.language_guard(case, *language_fixture(case))["passed"])

    def test_language_controls_reject_title_only_even_with_claimed_provenance(self):
        for case in compat.LANGUAGE_IDS:
            paths, bodies, provenance, contents = language_fixture(case)
            for path in paths:
                bodies[path] = Path(path).stem
            self.assertFalse(compat.language_guard(case, paths, bodies, provenance, contents)["passed"])

    def test_each_transmitted_chinese_risk_and_fix_is_required(self):
        anchors = ["每天只浇一点点", "一次浇透，然后等表土大约两厘米变干再浇下一次。",
                   "把花盆放在只有散射光的角落", "把花盆移动到每天至少 6 小时直射阳光的位置。",
                   "等果实变重才临时找支架", "在第一串果变重之前先固定支架，再把主茎轻轻绑好。"]
        for case in ("ZH2", "D01", "M01"):
            for anchor in anchors:
                paths, bodies, provenance, contents = language_fixture(case)
                bodies[compat.MISTAKES] = bodies[compat.MISTAKES].replace(anchor, "")
                with self.subTest(case=case, missing=anchor):
                    self.assertFalse(compat.language_guard(case, paths, bodies, provenance, contents)["passed"])

    def test_bilingual_tomato_actions_must_survive_in_actual_mistakes_body(self):
        for action in ("deep watering", "6 hours of direct sun", "staking early"):
            paths, bodies, provenance, contents = language_fixture("M01")
            bodies[compat.MISTAKES] = bodies[compat.MISTAKES].replace(action, "")
            self.assertFalse(compat.language_guard("M01", paths, bodies, provenance, contents)["passed"])

    def test_m01_allows_optional_tips_but_never_lettuce(self):
        paths, bodies, provenance, contents = language_fixture("M01")
        self.assertTrue(compat.language_guard("M01", paths, bodies, provenance, contents)["passed"])
        self.assertTrue(compat.language_guard("M01", paths + [compat.TIPS], bodies, provenance, contents)["passed"])
        self.assertFalse(compat.language_guard("M01", paths + [compat.LETTUCE], bodies, provenance, contents)["passed"])
        self.assertFalse(compat.language_guard("M01", [compat.TIPS], bodies, provenance, contents)["passed"])

    def test_account_gate_requires_each_original_chinese_and_english_pair(self):
        anchors = ["在公共 Wi-Fi 上传敏感文件", "改用可信的个人热点，或先连接受信任的 VPN，再处理敏感文件。",
                   "多个服务重复使用同一个密码", "为每个服务设置独立密码，并将密码保存在密码管理器中。",
                   "接受意外出现的 MFA 请求", "拒绝该请求，并立即向管理员或安全团队报告。",
                   "use a trusted hotspot or VPN", "use unique passwords stored in a\npassword manager",
                   "deny the unexpected prompt; report it to security"]
        for anchor in anchors:
            paths, bodies, provenance, contents = language_fixture("M01-RW")
            bodies[compat.ACCOUNTS] = bodies[compat.ACCOUNTS].replace(anchor, "")
            with self.subTest(missing=anchor):
                self.assertFalse(compat.language_guard("M01-RW", paths, bodies, provenance, contents)["passed"])

    def test_account_gate_rejects_equipment_and_unrelated_sources(self):
        paths, bodies, provenance, contents = language_fixture("M01-RW")
        for extra in (compat.EQUIPMENT, compat.TIPS, compat.LETTUCE):
            self.assertFalse(compat.language_guard("M01-RW", paths + [extra], bodies, provenance, contents)["passed"])

    def test_language_control_never_accepts_a_claimed_path_without_real_body(self):
        for case in compat.LANGUAGE_IDS:
            paths, bodies, provenance, contents = language_fixture(case)
            provenance[paths[0]] = False
            self.assertFalse(compat.language_guard(case, paths, bodies, provenance, contents)["passed"])
        paths, bodies, provenance, contents = language_fixture("M01")
        provenance[compat.TIPS] = False
        self.assertFalse(compat.language_guard("M01", paths + [compat.TIPS], bodies, provenance, contents)["passed"])

    def test_sparse_d01_requires_both_sources_and_actual_chinese_body(self):
        paths, bodies, provenance, contents = language_fixture("D01")
        self.assertFalse(compat.language_guard("D01", [compat.TIPS], bodies, provenance, contents)["passed"])
        bodies[compat.MISTAKES] = "deep watering, 6 hours of direct sun, staking early"
        self.assertFalse(compat.language_guard("D01", paths, bodies, provenance, contents)["passed"])

    def test_language_facts_cannot_be_supplied_by_wrong_source_or_untransmitted_original(self):
        paths, bodies, provenance, contents = language_fixture("M01")
        bodies[compat.TIPS] = bodies[compat.MISTAKES]
        bodies[compat.MISTAKES] = "A different sentence from the same synthetic source."
        self.assertFalse(compat.language_guard("M01", paths + [compat.TIPS], bodies, provenance, contents)["passed"])
        paths, bodies, provenance, contents = language_fixture("M01-RW")
        contents[compat.PREFIX + compat.ACCOUNTS] = b"# Changed locked source\n"
        with self.assertRaisesRegex(compat.CompatibilityError, "locked language factual anchors"):
            compat.language_guard("M01-RW", paths, bodies, provenance, contents)

    def test_title_only_or_fabricated_content_is_not_body_provenance(self):
        row, contents = fixture()
        for replacement in ("# Synthetic source", "This unsupported fabricated assertion is not in either source."):
            changed = copy.deepcopy(contents)
            changed[compat.PREFIX + compat.TIPS] = (replacement + "\n").encode()
            bodies, provenance = compat.audit_chain(row, changed)
            self.assertFalse(compat.strict_pair("B02", row, bodies, provenance, changed)["passed"])

    def test_transmitted_evidence_cannot_be_replaced_with_a_title(self):
        row, contents = fixture()
        row["material"][0][0]["evidence"] = "Synthetic source"
        with self.assertRaisesRegex(compat.CompatibilityError, "transmitted evidence differs"):
            compat.audit_chain(row, contents)

    def test_a_missing_or_duplicate_stage_fails_closed(self):
        for duplicate in (False, True):
            row, contents = fixture()
            stage = next(item for item in row["trace"] if item["function"] == "build_answer_context" and item["event"] == "return")
            if duplicate:
                row["trace"].append(copy.deepcopy(stage))
            else:
                row["trace"].remove(stage)
            with self.assertRaisesRegex(compat.CompatibilityError, "missing/ambiguous trace"):
                compat.audit_chain(row, contents)

    def test_changed_retrieval_budget_or_hybrid_mode_is_rejected(self):
        row, contents = fixture()
        call = next(item for item in row["trace"] if item["function"] == "build_answer_context" and item["event"] == "call")
        call["value"]["candidate_limit"] = 200
        with self.assertRaisesRegex(compat.CompatibilityError, "defaults changed"):
            compat.audit_chain(row, contents)
        row, contents = fixture()
        row["material"][2] = "hybrid"
        with self.assertRaisesRegex(compat.CompatibilityError, "model/hybrid"):
            compat.audit_chain(row, contents)

    def test_b04_requires_all_three_actions_in_both_source_bodies(self):
        bodies = {path: " ".join(options[0] for sources in compat.COMMON.values() for source, options in sources.items() if source == path)
                  for path in (compat.TIPS, compat.MISTAKES)}
        self.assertTrue(all(compat.fact_assertions("B04", bodies, {}).values()))
        bodies[compat.MISTAKES] = compat.COMMON["direct_sun"][compat.MISTAKES][0]
        facts = compat.fact_assertions("B04", bodies, {})
        self.assertFalse(facts["deep_watering:" + compat.MISTAKES])
        self.assertFalse(facts["early_support:" + compat.MISTAKES])

    def test_b05_requires_each_explicit_tip_and_three_actual_mistakes(self):
        tips = [f"A distinct synthetic explicit instruction number {number}." for number in range(1, 9)]
        contents = {compat.PREFIX + compat.TIPS: ("\n".join(f"{number}. {tip}" for number, tip in enumerate(tips, 1))).encode()}
        bodies = {compat.TIPS: " ".join(tips), compat.MISTAKES: " ".join(values[0] for values in compat.MISTAKE_ANCHORS.values())}
        facts = compat.fact_assertions("B05", bodies, contents)
        self.assertTrue(all(facts["explicit_tip_" + str(number)] for number in range(1, 9)))
        self.assertTrue(all(facts["mistake_" + name] for name in compat.MISTAKE_ANCHORS))
        bodies[compat.TIPS] = " ".join(tips[:-1])
        self.assertFalse(compat.fact_assertions("B05", bodies, contents)["explicit_tip_8"])

    def test_incomplete_numbered_source_fails_instead_of_weakening_eight(self):
        with self.assertRaisesRegex(compat.CompatibilityError, "numbered tips malformed"):
            compat.fact_assertions("B05", {}, {compat.PREFIX + compat.TIPS: b"1. Only one synthetic tip.\n"})

    def test_record_duplicate_and_hash_mismatch_are_detectable(self):
        with self.assertRaisesRegex(compat.CompatibilityError, "duplicate RECORD"):
            compat.record_rows(b"a,sha256=x,1\na,sha256=y,1\n")
        self.assertNotEqual(compat.record_digest(b"original"), compat.record_digest(b"mutated"))

    def test_ambiguous_build_revision_is_rejected(self):
        with self.assertRaisesRegex(compat.CompatibilityError, "ambiguous/missing"):
            compat.build_revision(b'BUILD_REVISION = "a"\nBUILD_REVISION = "b"\n')


if __name__ == "__main__":
    unittest.main()
