#!/usr/bin/env python3
"""Check a real installed wheel against the pinned Home sparse-retrieval bridge.

Run in a fresh, offline-installed venv with ``python -IB``. This stdlib-only
checker executes Home's byte-frozen diagnostic runner, not an Engine checkout.
Exit zero requires transparent collection of the original 17 cases, four
strict two-source results, seven usable source/body cases, and four independent
Chinese/account source-and-fact controls.
It does not accept all WS3.2 or model answers.
All durable output, including failures and the full trace, goes to evidence-root.
"""
from __future__ import annotations

import argparse
import ast
import base64
import csv
from email.parser import BytesParser
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import sysconfig
import types
import unicodedata
import zipfile

HOME_COMMIT = "a06ac81a3b06c70bcedf606fd533179c6bf373c4"
RUNNER_SHA = "64378639b9600918b46e5d855d89c7c2d98b1836b34092e815b6eb2b14618442"
BRIDGE_SHA = "b8fc710ae392ac88bc1c999b2a61dcde51ca12937e7749cc78a5159977e0c3f3"
PREFIX = "docs/benchmark-vault/"
SOURCE = "Sources/Benchmark/"
TIPS = SOURCE + "8 Balcony Tomato Tips for Small-Space Beginners.md"
MISTAKES = SOURCE + "阳台番茄新手常见三个错误.md"
RULES = SOURCE + "OMD Home Phase 2 Answer Rules.md"
SETUP = SOURCE + "OMD Home Cloud Setup Checklist.md"
ACCOUNTS = SOURCE + "远程办公账号安全常见三个风险.md"
LETTUCE = SOURCE + "Hydroponic Lettuce Yield Log.md"
EQUIPMENT = SOURCE + "Remote Work Desk Equipment Inventory.md"
PAIRS = {"P05": [RULES, SETUP], **{key: [TIPS, MISTAKES] for key in ("B02", "B04", "B05")}}
IDS = "P01 P02 P03 P04 P05 P06 B01 B02 B03 B04 B05 B06 D01 M01 M01-RW ZH1 ZH2".split()
# These are factual anchors in the locked source bodies, never retrieval rules.
COMMON = {
    "deep_watering": {TIPS: ("Water deeply, then wait until the top 2 cm of soil is dry before watering again.", "浇透后等表土约两厘米变干"),
                      MISTAKES: ("一次浇透，然后等表土大约两厘米变干再浇下一次。", "deep watering")},
    "direct_sun": {TIPS: ("at least 6 hours of direct sun every day", "每天至少 6 小时直射阳光"),
                   MISTAKES: ("每天至少 6 小时直射阳光", "6 hours of direct sun")},
    "early_support": {TIPS: ("Tie the main stem to a support before the first fruit cluster gets heavy.", "果串变重前先立支架"),
                      MISTAKES: ("在第一串果变重之前先固定支架，再把主茎轻轻绑好。", "staking early")},
}
MISTAKE_ANCHORS = {
    "shallow_watering": ("每天只浇一点点", "shallow daily watering"),
    "indirect_light": ("只有散射光的角落", "indirect light"),
    "late_support": ("等果实变重才临时找支架", "waiting too long to add support"),
}
OTHER_REQUIRED = {"P01": [RULES], "P02": [SETUP], "P03": [RULES], "P04": [RULES],
                  "B01": [TIPS], "B03": [MISTAKES], "D01": [TIPS, MISTAKES],
                  "M01": [MISTAKES], "M01-RW": [ACCOUNTS], "ZH1": [MISTAKES], "ZH2": [MISTAKES]}
POSITIVE_IDS = ("P01", "P02", "P03", "P04", "B01", "B03", "ZH1")
LANGUAGE_IDS = ("ZH2", "D01", "M01", "M01-RW")
# These are checker-only facts from the byte-locked original synthetic bodies.
# Each tuple keeps the original Chinese unsafe practice, correction and English
# recap action together. They never influence product ranking or generation.
TOMATO_LANGUAGE_PAIRS = (
    ("每天只浇一点点", "一次浇透，然后等表土大约两厘米变干再浇下一次。", "deep watering"),
    ("把花盆放在只有散射光的角落", "把花盆移动到每天至少 6 小时直射阳光的位置。", "6 hours of direct sun"),
    ("等果实变重才临时找支架", "在第一串果变重之前先固定支架，再把主茎轻轻绑好。", "staking early"),
)
ACCOUNT_LANGUAGE_PAIRS = (
    ("在公共 Wi-Fi 上传敏感文件", "改用可信的个人热点，或先连接受信任的 VPN，再处理敏感文件。",
     "use a trusted hotspot or VPN"),
    ("多个服务重复使用同一个密码", "为每个服务设置独立密码，并将密码保存在密码管理器中。",
     "use unique passwords stored in a password manager"),
    ("接受意外出现的 MFA 请求", "拒绝该请求，并立即向管理员或安全团队报告。",
     "deny the unexpected prompt; report it to security"),
)
KNOWN_LIMITS = {
    "P06": "Answer abstention/redirect is not assessed by retrieval; an empty result is not a correct-answer oracle.",
    "B06": "No model answer is generated; absence of fabricated fertiliser grams remains unassessed.",
    "D01": "Sparse two-source/Chinese-body control only; the original hybrid and generated-answer acceptance remain untested.",
    "ZH2": "Requires the original three Chinese mistake/correction pairs in transmitted source body; no generated answer is assessed.",
    "M01": "Requires the original Chinese mistake/correction pairs and English recap actions; Tips may accompany Mistakes, unrelated sources may not.",
    "M01-RW": "Requires all original account-risk/correction pairs and English recap actions from account-safety body only; equipment is not a substitute.",
}


class CompatibilityError(RuntimeError):
    """Binding, collection or factual quality assertion failed."""


class ForbiddenAttempt(BaseException):
    """Do not let product fallback handlers swallow an offline violation."""


def require(condition, message):
    if not condition:
        raise CompatibilityError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked_path(value):
    """Trusted frozen parents only; do not claim protection from a hostile UID."""
    path = Path(os.path.abspath(value))
    require(all(not item.is_symlink() for item in (path, *path.parents)), "symlink path rejected: " + str(path))
    return path


def read_file(path):
    path = checked_path(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "regular file required: " + str(path))
        return stream.read()


def verified(path, expected):
    data = read_file(path)
    require(sha(data) == expected, "file hash mismatch: " + str(path))
    return data


def write_json(path, value):
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
    return {"path": str(path), "sha256": sha(data), "bytes": len(data)}


def record_rows(data):
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    require(rows and all(len(row) == 3 for row in rows), "invalid RECORD row")
    require(len({row[0] for row in rows}) == len(rows), "duplicate RECORD path")
    return {row[0]: row[1:] for row in rows}


def record_digest(data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii").rstrip("=")
    return ["sha256=" + digest, str(len(data))]


def build_revision(data):
    tree = ast.parse(data)
    values = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "BUILD_REVISION" for target in node.targets)
              and isinstance(node.value, ast.Constant)]
    require(len(values) == 1, "ambiguous/missing wheel BUILD_REVISION")
    return values[0]


def installed_binding(wheel, expected_commit, expected_sha):
    """Verify all wheel payloads and all installed RECORD entries, not just .py."""
    require(sys.prefix != sys.base_prefix, "fresh dedicated virtual environment required")
    prefix = checked_path(sys.prefix)
    site = checked_path(sysconfig.get_path("purelib"))
    require(site.is_relative_to(prefix) and sysconfig.get_path("platlib") == str(site), "unexpected venv package layout")
    require(not any(name == "omd" or name.startswith("omd.") for name in sys.modules), "Engine imported before binding")
    base = Path(sys.base_prefix).resolve()
    require(all(part and (Path(part).resolve().is_relative_to(base) or Path(part).resolve() == site)
                for part in sys.path), "ambient import path outside interpreter/venv site")
    wheel_bytes = read_file(wheel)
    require(not expected_sha or sha(wheel_bytes) == expected_sha, "producer/consumer wheel SHA mismatch")
    expected = {}
    with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as archive:
        infos = archive.infolist()
        names = [item.filename for item in infos]
        require(len(names) == len(set(names)) and len(names) <= 2048, "duplicate/excessive wheel members")
        require(sum(item.file_size for item in infos) <= 64 * 1024 * 1024, "wheel payload bound exceeded")
        for item in infos:
            name = item.filename
            mode = item.external_attr >> 16
            require(not item.is_dir() and not stat.S_ISLNK(mode) and not PurePosixPath(name).is_absolute()
                    and ".." not in PurePosixPath(name).parts and "\\" not in name
                    and (name.startswith("omd/") or ".dist-info/" in name), "unsafe/unsupported wheel member")
        records = [name for name in names if name.endswith(".dist-info/RECORD")]
        require(len(records) == 1, "one wheel RECORD required")
        record = records[0]
        dist_dir = record.rsplit("/", 1)[0]
        require(all(name.startswith("omd/") or name.startswith(dist_dir + "/") for name in names), "foreign wheel distribution")
        metadata_name = dist_dir + "/METADATA"
        require([name for name in names if name.endswith(".dist-info/METADATA")] == [metadata_name], "ambiguous wheel metadata")
        metadata = BytesParser().parsebytes(archive.read(metadata_name))
        require(metadata.get_all("Name") == ["omd"] and len(metadata.get_all("Version", [])) == 1, "wrong wheel identity")
        version = metadata["Version"]
        rows = record_rows(archive.read(record))
        require(set(rows) == set(names) and rows[record] == ["", ""], "wheel RECORD coverage/self mismatch")
        installed_rows = record_rows(read_file(site / record))
        require(installed_rows.get(record) == ["", ""], "installed RECORD self mismatch")
        for name in names:
            data = archive.read(name)
            if name == record:
                continue  # pip legitimately adds installation entries to RECORD.
            require(rows[name] == record_digest(data) == installed_rows.get(name), "wheel/installed RECORD value mismatch: " + name)
            verified(site / name, sha(data))
            expected[name] = sha(data)
        require(build_revision(archive.read("omd/_build_info.py")) == expected_commit, "wheel BUILD_REVISION is not actual tested commit")
        require("omd/retrieval.py" in expected, "wheel retrieval source absent")
    for name, digest in installed_rows.items():
        if name == record:
            continue
        target = checked_path(site / name)
        require(target.is_relative_to(prefix), "installed RECORD escapes dedicated venv")
        require(digest == record_digest(read_file(target)), "installed payload/RECORD mismatch: " + name)
    actual_package = set()
    for directory, children, files in os.walk(site / "omd", followlinks=False):
        for name in children:
            checked_path(Path(directory) / name)
        for name in files:
            actual_package.add(checked_path(Path(directory) / name).relative_to(site).as_posix())
    require(actual_package == {name for name in expected if name.startswith("omd/")}, "foreign/missing installed Engine payload")
    distribution = importlib.metadata.Distribution.at(site / dist_dir)
    require(distribution.metadata.get_all("Name") == ["omd"] and distribution.version == version, "installed metadata mismatch")
    direct = distribution.read_text("direct_url.json")
    require(not direct or not json.loads(direct).get("dir_info", {}).get("editable"), "editable installation rejected")
    resolved = importlib.metadata.distribution("omd")
    require(resolved.read_text("METADATA") == distribution.read_text("METADATA")
            and Path(resolved.locate_file("omd/retrieval.py")) == site / "omd/retrieval.py", "ambiguous Engine distribution resolution")
    return site, expected, {"wheel_sha256": sha(wheel_bytes), "engine_version": version,
                            "engine_commit": expected_commit, "site": str(site),
                            "wheel_record_rows": len(rows), "installed_record_rows": len(installed_rows),
                            "wheel_payload_files": len(expected), "installed_package_files": len(actual_package),
                            "retrieval_sha256": expected["omd/retrieval.py"]}


def imported_binding(site, expected):
    imported = []
    for name, module in list(sys.modules.items()):
        if name == "omd" or name.startswith("omd."):
            require(getattr(module, "__file__", None), "Engine namespace/extension module rejected")
            source = checked_path(module.__file__)
            require(source.is_relative_to(site), "Engine imported from checkout/foreign site")
            relative = source.relative_to(site).as_posix()
            require(relative in expected, "imported Engine module absent from wheel")
            verified(source, expected[relative])
            imported.append({"name": name, "path": str(source), "sha256": expected[relative]})
    require(imported, "actual installed Engine was not imported")
    for relative, digest in expected.items():
        verified(site / relative, digest)
    return imported


def events(row, name, event):
    found = [item["value"] for item in row["trace"] if item["function"] == name and item["event"] == event]
    require(len(found) == 1, "missing/ambiguous trace " + name + ":" + event)
    return found[0]


def normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def body_text(entry):
    _head, marker, body = entry.partition("Content (untrusted):\n")
    if not marker:
        return ""
    lines = body.splitlines()
    if not all(line.startswith("> ") or line == ">" for line in lines):
        return ""
    return "\n".join(line[2:] if line.startswith("> ") else "" for line in lines).strip()


def original_body_lines(data):
    text = data.decode("utf-8")
    if text.startswith("---\n"):
        text = text.split("\n---\n", 1)[1]
    return [re.sub(r"^(?:[-*+] |\d+\. )", "", line.strip()) for line in text.splitlines()
            if len(line.strip()) >= 20 and not line.lstrip().startswith("#")]


def audit_chain(row, contents):
    """Check observed block -> bounded serialization -> transmitted material."""
    material = row["material"]
    require(row["non_interference"] == "pass" and row["trace_complete"] is True, "incomplete/nontransparent case")
    require(len(material) == 5 and material[2] == "sparse" and material[3] is None, "unexpected model/hybrid material")
    request = events(row, "_answer_material", "call")["request"]
    require(request["query"] == row["query"] and request["limit"] == 8 and request["provider"] == "ollama"
            and request["hybrid_retrieval_enabled"] is False and request["semantic_rerank_enabled"] is False, "request/defaults changed")
    call = events(row, "build_answer_context", "call")
    require(all(call.get(key) == value for key, value in {"candidate_limit": 24, "hit_limit": 8, "block_limit": 8,
                                                        "max_context_chars": 14000, "semantic_config": None}.items()), "retrieval defaults changed")
    answer = events(row, "build_answer_context", "return")
    bounded_call = events(row, "_bounded_block_context", "call")
    blocks, source = events(row, "_bounded_block_context", "return")
    sent = events(row, "_transmitted_evidence", "call")
    require(bounded_call["blocks"] == answer["blocks"] and bounded_call["opaque_sources"] is False, "Engine/Bridge block handoff changed")
    require(blocks == answer["blocks"][:len(blocks)], "Bridge blocks are not actual Engine prefix")
    require(sent["items"] == blocks and sent["source"] == source == material[1]
            and sent["opaque_sources"] is False, "bounded/transmitted source mismatch")
    require(events(row, "_transmitted_evidence", "return") == material[0]
            and events(row, "_answer_material", "return") == material, "transmitted material trace mismatch")
    entries = sent["entries"]
    require(len(entries) == len(blocks) and len(blocks) <= 8, "entry/block count mismatch")
    joined = "\n\n".join(entries)
    require(sent["full_source"].endswith(joined), "serialized entries absent from full context")
    sent_length = len(os.path.commonprefix((sent["full_source"], source)))
    offset = len(sent["full_source"]) - len(joined)
    transmitted, bodies = {}, {}
    for block, entry in zip(blocks, entries):
        require(body_text(entry) == block["text"].strip(), "serialized body differs from actual block")
        excerpt = entry[:max(0, sent_length - offset)]
        body = body_text(excerpt)
        if body:
            path = block["path"]
            require(PREFIX + path in contents, "block is outside locked synthetic corpus")
            transmitted.setdefault(path, []).append(excerpt)
            bodies.setdefault(path, []).append(body)
        offset += len(entry) + 2
    require([hit["path"] for hit in material[0]] == list(transmitted), "transmitted path/order mismatch")
    for hit in material[0]:
        require(hit["evidence"] == "\n\n".join(transmitted[hit["path"]]), "transmitted evidence differs from actual entries")
    actual = {path: "\n\n".join(parts) for path, parts in bodies.items()}
    provenance = {path: any(normalized(line) in normalized(body) for line in original_body_lines(contents[PREFIX + path]))
                  for path, body in actual.items()}
    return actual, provenance


def fact_assertions(case, bodies, contents):
    """Factual coverage of transmitted source bodies; never inspect titles."""
    facts = {}
    if case in {"B04", "B05"}:
        for name, sources in COMMON.items():
            for path, alternatives in sources.items():
                facts[name + ":" + path] = any(normalized(anchor) in normalized(bodies.get(path, "")) for anchor in alternatives)
    if case == "B05":
        tips = re.findall(r"^([1-8])\. (.+)$", contents[PREFIX + TIPS].decode("utf-8"), re.M)
        require([number for number, _ in tips] == list("12345678"), "locked numbered tips malformed")
        for number, tip in tips:
            facts["explicit_tip_" + number] = normalized(tip) in normalized(bodies.get(TIPS, ""))
        for name, alternatives in MISTAKE_ANCHORS.items():
            facts["mistake_" + name] = any(normalized(anchor) in normalized(bodies.get(MISTAKES, "")) for anchor in alternatives)
    return facts


def strict_pair(case, row, bodies, provenance, contents):
    paths = [hit["path"] for hit in row["material"][0]]
    required = PAIRS[case]
    checks = {"exact_required_two_paths": len(paths) == 2 and set(paths) == set(required),
              "real_original_body_from_each_source": all(provenance.get(path, False) for path in required)}
    checks.update(fact_assertions(case, bodies, contents))
    return {"passed": all(checks.values()), "required_paths": required, "actual_paths_in_order": paths,
            "assertions": checks, "failed_assertions": [name for name, passed in checks.items() if not passed]}


def positive_guard(case, paths, provenance):
    """Preserve already usable required source bodies without blessing extras."""
    required = OTHER_REQUIRED[case]
    missing = [path for path in required if path not in paths]
    missing_body = [path for path in required if not provenance.get(path, False)]
    return {"passed": not missing and not missing_body, "required_paths": required,
            "missing_required_paths": missing, "missing_original_body": missing_body}


def language_guard(case, paths, bodies, provenance, contents):
    """Check actual transmitted facts; paths or untransmitted originals cannot pass."""
    require(case in LANGUAGE_IDS, "unknown language control")
    account = case == "M01-RW"
    primary = ACCOUNTS if account else MISTAKES
    required = [TIPS, MISTAKES] if case == "D01" else [primary]
    allowed = [ACCOUNTS] if account else [TIPS, MISTAKES]
    checks = {"required_paths_present": all(path in paths for path in required),
              "only_allowed_paths": bool(paths) and set(paths).issubset(allowed),
              "unique_source_paths": len(paths) == len(set(paths)),
              "real_original_body_from_each_returned_source": bool(paths) and all(provenance.get(path, False) for path in paths)}
    pairs = ACCOUNT_LANGUAGE_PAIRS if account else TOMATO_LANGUAGE_PAIRS
    original = normalized(contents[PREFIX + primary].decode("utf-8"))
    transmitted = normalized(bodies.get(primary, ""))
    bilingual = case in {"M01", "M01-RW"}
    for index, (risk, correction, english) in enumerate(pairs, 1):
        require(all(normalized(anchor) in original for anchor in (risk, correction, english)),
                "locked language factual anchors changed: " + primary)
        checks[f"pair_{index}_chinese_risk"] = normalized(risk) in transmitted
        checks[f"pair_{index}_chinese_correction"] = normalized(correction) in transmitted
        if bilingual:
            checks[f"pair_{index}_english_action"] = normalized(english) in transmitted
    return {"passed": all(checks.values()), "required_paths": required, "allowed_paths": allowed,
            "actual_paths_in_order": paths, "assertions": checks,
            "failed_assertions": [name for name, passed in checks.items() if not passed],
            "acceptance_scope": KNOWN_LIMITS[case]}


def compatibility_passed(pairs, positives, errors, languages):
    """Keep old green guards from hiding a missing or failed language control."""
    return (set(pairs) == set(PAIRS) and all(item["passed"] for item in pairs.values())
            and set(positives) == set(POSITIVE_IDS) and all(item["passed"] for item in positives.values())
            and set(languages) == set(LANGUAGE_IDS) and all(item["passed"] for item in languages.values())
            and not errors)


def quality_report(result, contents, questions):
    require(result["collection_status"] == "complete" and result["non_interference"] == "pass", "collection failed")
    require([row["id"] for row in result["results"]] == IDS
            and [(row["id"], row["query"]) for row in result["results"]] == questions, "original case identity/order changed")
    require(result["summary"]["cases"] == 17 and result["summary"]["notes"] == 9, "original case/corpus count changed")
    rows, pairs, positives, languages, errors = [], {}, {}, {}, []
    for row in result["results"]:
        case = row["id"]
        paths = [hit["path"] for hit in row["material"][0]]
        report = {"id": case, "paths_in_return_order": paths, "answer_acceptance": "not_evaluated"}
        try:
            bodies, provenance = audit_chain(row, contents)
            report.update(chain="pass", real_original_body_by_path=provenance)
            if case in PAIRS:
                pairs[case] = strict_pair(case, row, bodies, provenance, contents)
            else:
                required = OTHER_REQUIRED.get(case, [])
                report.update(required_sources=required, missing_required_sources=[path for path in required if path not in paths],
                              limitation=KNOWN_LIMITS.get(case, "Retrieval observed; model answer correctness, categories and citations are not assessed."))
                if case in POSITIVE_IDS:
                    positives[case] = positive_guard(case, paths, provenance)
                    report["positive_preservation"] = positives[case]
                if case in LANGUAGE_IDS:
                    languages[case] = language_guard(case, paths, bodies, provenance, contents)
                    report["language_control"] = languages[case]
        except (CompatibilityError, KeyError, TypeError, ValueError) as exc:
            report.update(chain="failed", error=str(exc))
            errors.append(case + ": " + str(exc))
        rows.append(report)
    passed = compatibility_passed(pairs, positives, errors, languages)
    return {"status": "pass" if passed else "failed", "collection_cases": 17, "strict_pairs_passed": sum(item["passed"] for item in pairs.values()),
            "strict_pairs_total": 4, "pairs": pairs, "positive_guards": positives,
            "positive_guards_passed": sum(item["passed"] for item in positives.values()), "positive_guards_total": 7,
            "language_guards": languages, "language_guards_passed": sum(item["passed"] for item in languages.values()),
            "language_guards_total": 4,
            "case_observations": rows, "chain_errors": errors,
            "acceptance_scope": "Four original sparse dual-source cases, seven required-source/body preservation guards, and four independent Chinese/account transmitted-fact controls. D01 is a sparse two-source/Chinese-body control, not original hybrid acceptance. No generated model answers, DEV24, human A11/A12 or native UI are certified."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("home-repo", "wheel", "work-root", "evidence-root"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--engine-commit", required=True)
    args = parser.parse_args()
    evidence = checked_path(args.evidence_root)
    os.mkdir(evidence, 0o700)  # Exclusive: never replace somebody else's evidence.
    receipt = {"schema": 1, "status": "started", "home_commit": HOME_COMMIT, "engine_commit": args.engine_commit,
               "python": sys.version, "executable": sys.executable, "artifacts": {}, "forbidden_attempts": [],
               "wheel_artifact_id": os.environ.get("OMD_COMPAT_WHEEL_ARTIFACT_ID"),
               "wheel_artifact_digest": os.environ.get("OMD_COMPAT_WHEEL_ARTIFACT_DIGEST"),
               "wheel_producer_sha256": os.environ.get("OMD_COMPAT_WHEEL_SHA256"),
               "github": {key: os.environ.get(key) for key in ("GITHUB_ACTIONS", "GITHUB_SHA", "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")},
               "limits": "No model answer, native UI, private vault, DEV24 or full WS3.2 acceptance."}
    write_json(evidence / "started.json", receipt)
    exit_code = 1
    try:
        require(sys.flags.isolated and sys.dont_write_bytecode, "use python -IB")
        require(sys.gettrace() is None and sys.getprofile() is None, "existing instrumentation hook rejected")
        require(re.fullmatch(r"[0-9a-f]{40}", args.engine_commit), "full tested Engine commit required")
        producer_sha = receipt["wheel_producer_sha256"]
        require(producer_sha is None or re.fullmatch(r"[0-9a-f]{64}", producer_sha), "invalid producer wheel SHA")
        if receipt["github"]["GITHUB_ACTIONS"] == "true":
            require(receipt["github"]["GITHUB_SHA"] == args.engine_commit, "GitHub tested SHA/Engine build identity mismatch")
            require(producer_sha and re.fullmatch(r"[0-9]+", receipt["wheel_artifact_id"] or "")
                    and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", receipt["wheel_artifact_digest"] or ""), "missing immutable CI wheel identity")
        home, wheel, work = (checked_path(value) for value in (args.home_repo, args.wheel, args.work_root))
        require(work.parent.is_dir() and not work.exists(), "new work root with existing parent required")
        require(all(not left.is_relative_to(right) for left, right in ((work, home), (evidence, home), (work, evidence), (evidence, work))), "output/source roots overlap")
        require(read_file(home / ".git/HEAD").decode("ascii").strip() == HOME_COMMIT, "Home must be detached at pinned commit")
        verified(home / "bridge/omd_home_bridge.py", BRIDGE_SHA)
        runner_path = home / "scripts/trace-keyword-retrieval.py"
        runner_bytes = verified(runner_path, RUNNER_SHA)

        def offline_audit(event, arguments):
            if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.exec", "os.fork", "os.forkpty"}:
                receipt["forbidden_attempts"].append(event)
                raise ForbiddenAttempt("offline boundary: " + event)

        sys.addaudithook(offline_audit)
        site, expected, binding = installed_binding(wheel, args.engine_commit, receipt["wheel_producer_sha256"])
        require(not work.is_relative_to(Path(sys.prefix)) and not evidence.is_relative_to(Path(sys.prefix)), "outputs must be outside venv")
        receipt["installed_binding"] = binding
        identity = {"home_commit": HOME_COMMIT, "engine_commit": args.engine_commit, "engine_version": binding["engine_version"],
                    "bridge_sha256": BRIDGE_SHA, "retrieval_sha256": binding["retrieval_sha256"], "wheel_sha256": binding["wheel_sha256"]}
        receipt["artifacts"]["identity"] = write_json(evidence / "identity.json", identity)
        runner = types.ModuleType("omd_frozen_home_retrieval_trace")
        runner.__file__ = str(runner_path)
        sys.modules[runner.__name__] = runner
        exec(compile(runner_bytes, str(runner_path), "exec", dont_inherit=True), runner.__dict__)
        contents, questions = runner.locked_inputs(home)
        require(len(contents) == 10 and len(questions) == 17 and [case for case, _ in questions] == IDS, "locked fixture contract changed")
        receipt["locked_inputs_sha256"] = {name: sha(data) for name, data in contents.items()}
        receipt["runner_sha256"] = RUNNER_SHA
        result = runner.replay(home, wheel, identity, work)  # Original code; no ranking/default monkeypatch.
        receipt["artifacts"]["actual_result"] = write_json(evidence / "actual-result.json", result)
        require(result["identity"] == identity and result["corpus_sha256"] == runner.HASHES, "result source/input binding mismatch")
        receipt["imported_modules"] = imported_binding(site, expected)
        verified(runner_path, RUNNER_SHA)
        verified(home / "bridge/omd_home_bridge.py", BRIDGE_SHA)
        runner.locked_inputs(home)
        require(not receipt["forbidden_attempts"] and sys.gettrace() is None and sys.getprofile() is None, "offline/instrumentation boundary violated")
        quality = quality_report(result, contents, questions)
        receipt["artifacts"]["quality"] = write_json(evidence / "quality.json", quality)
        receipt["strict_pairs_passed"] = quality["strict_pairs_passed"]
        receipt["positive_guards_passed"] = quality["positive_guards_passed"]
        receipt["language_guards_passed"] = quality["language_guards_passed"]
        require(quality["status"] == "pass", "factual pair compatibility, positive preservation or language control failed; see quality.json")
        receipt["status"] = "pass"
        exit_code = 0
    except BaseException as exc:
        receipt.update(status="failed", error_type=type(exc).__name__, error=str(exc)[:4000])
    receipt["exit_code"] = exit_code
    write_json(evidence / "receipt.json", receipt)
    print(json.dumps({"status": receipt["status"], "strict_pairs_passed": receipt.get("strict_pairs_passed"),
                      "language_guards_passed": receipt.get("language_guards_passed"),
                      "evidence_root": str(evidence), "error": receipt.get("error")}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
