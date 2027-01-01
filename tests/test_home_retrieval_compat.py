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
        self.assertTrue(compat.compatibility_passed(pairs, positives, []))
        for paths, provenance in (([], {}), ([compat.RULES], {compat.RULES: False})):
            changed = copy.deepcopy(positives)
            changed["P01"] = compat.positive_guard("P01", paths, provenance)
            self.assertFalse(compat.compatibility_passed(pairs, changed, []))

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
