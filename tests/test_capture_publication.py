"""Isolated fake-converter regressions; never invokes conversion or a registered vault."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import pytest

from omd import _io, _manifest, capture


RAW = "# Example title\n\nOrchid station uses a blue key on Tuesday.\n"
CREATED = "2026-12-27T07:07:36+00:00"
RECOGNITION = {"asr": {"requested": "auto", "detected": "en"}, "future_field": {"preserve": True}}


class CapturePublicationTests(unittest.TestCase):
    @pytest.fixture(autouse=True)
    def isolated_output_directory(self, tmp_path):
        self.root = tmp_path

    def setUp(self) -> None:
        self.destination = self.root / "output"
        self.source = self.root / "synthetic-input.html"
        self.source.write_text("<h1>Synthetic input</h1>", encoding="utf-8")
        self.preflight = {
            "detected_type": "document_file", "extension": ".html", "probable_backend": "unit-converter",
            "metadata": {"path": str(self.source)}, "needs_network": False, "needs_cookies": False,
            "needs_tools": [], "risks": [], "warnings": [], "untrusted": False,
        }
        self.done: list[str] = []
        self.routes: list[Path] = []
        self.publications: list[tuple[Path, str]] = []
        self.route_observer = None
        self.route_result = 0
        self.route_exception: BaseException | None = None
        self.raw = RAW
        self.real_replace = os.replace
        for target, value in (
            ("omd._preflight.inspect_target", lambda _source: self.preflight),
            ("omd.cli.route_one", self.route),
            ("omd._events.done", self.done.append),
            ("omd.capture._resolve_memory_model", lambda _model: "unit-no-model"),
            ("omd.capture.recommended_local_text_model", lambda: "unit-no-model"),
            ("omd.capture._now_iso", lambda: CREATED),
            ("omd._io.os.replace", self.observe_replace),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def visible_matching_notes(self) -> list[Path]:
        return [
            path for path in self.destination.rglob("*.md")
            if not any(part.startswith(".") for part in path.relative_to(self.destination).parts)
            and "Orchid station" in path.read_text(encoding="utf-8")
        ]

    def observe_replace(self, source, destination):
        result = self.real_replace(source, destination)
        path = Path(destination)
        if path.suffix == ".md" and not path.name.startswith(".") and path.is_relative_to(self.destination):
            self.publications.append((path, path.read_text(encoding="utf-8")))
        return result

    def route(self, _source, output_path, *_args, **_kwargs):
        output = Path(output_path)
        self.routes.append(output)
        self.assertEqual(output.suffix, ".md")
        self.assertEqual(output.parent, self.destination / "Sources" / "Documents")
        _io.write_atomic(output, self.raw)
        if self.route_observer:
            self.route_observer(output)
        # Real adapters can rewrite Markdown and produce recognition metadata.
        _io.write_atomic(output, "---\nconverter: unit\n---\n\n" + self.raw)
        _manifest.write_manifest_for_output(
            output, source=str(self.source), backend="unit-converter", transcript_language="en",
            recognition=RECOGNITION,
        )
        sidecar = output.with_suffix(".omd.json")
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        payload["created_at"] = CREATED
        _io.write_atomic(sidecar, json.dumps(payload))
        if self.route_exception:
            raise self.route_exception
        return self.route_result

    def run_capture(self, **kwargs):
        return capture.capture_one(str(self.source), self.destination, agent_safe=True, **kwargs)

    def test_conversion_has_no_visible_provisional_markdown(self):
        def observe(_output):
            self.assertEqual(self.visible_matching_notes(), [], "raw conversion must remain hidden until complete publication")
        self.route_observer = observe
        result = self.run_capture()
        self.assertEqual(result.return_code, 0)
        self.assertTrue(self.routes[0].name.startswith("."))
        self.assertFalse(self.routes[0].exists())

    def test_only_complete_title_note_is_published_once(self):
        result = self.run_capture()
        matching = [(path, body) for path, body in self.publications if "Orchid station" in body]
        self.assertEqual([path for path, _body in matching], [result.output_path])
        self.assertEqual(result.output_path.name, "Example title.md")
        body = matching[0][1]
        self.assertTrue(body.startswith('---\ntitle: "Example title"\n'))
        self.assertIn("## Full Content", body)
        self.assertIn(str(self.source), body)
        self.assertNotIn("converter: unit", body)

    def test_final_manifest_identity_recognition_index_and_done(self):
        result = self.run_capture()
        manifest = json.loads(result.output_path.with_suffix(".omd.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["created_at"], CREATED)
        self.assertEqual(manifest["transcript_language"], "en")
        self.assertEqual(manifest["recognition"]["future_field"], RECOGNITION["future_field"])
        self.assertEqual(manifest["output"], str(result.output_path))
        self.assertEqual(manifest["capture_id"], _manifest.capture_id_for(source=str(self.source), output_path=result.output_path))
        self.assertEqual(manifest["metadata"]["capture"]["capture_id"], manifest["capture_id"])
        self.assertEqual(manifest["content_checksum"], hashlib.sha256(result.output_path.read_bytes()).hexdigest())
        self.assertEqual(self.done, [str(result.output_path)])
        self.assertIn("[[Sources/Documents/Example title|Example title]]", result.index_path.read_text(encoding="utf-8"))
        self.assertFalse(any(path.name.startswith(".omd-capture-") for path in self.destination.rglob("*")))

    def test_title_collisions_and_no_heading_keep_existing_rules(self):
        first = self.run_capture()
        second = self.run_capture()
        self.assertEqual(second.output_path.name, "Example title-2.md")
        self.assertEqual(first.output_path.read_bytes(), second.output_path.read_bytes())
        self.raw = "Orchid station without a heading.\n"
        fallback = self.run_capture()
        self.assertEqual(fallback.output_path.name, "synthetic-input.md")
        self.assertEqual(fallback.title, "synthetic-input")

    def test_failed_route_cleans_only_stage_without_done_or_index(self):
        self.route_result = 7
        result = self.run_capture()
        self.assertEqual(result.return_code, 7)
        self.assertFalse(result.output_path.name.startswith("."))
        self.assertEqual(self.visible_matching_notes(), [])
        self.assertFalse(result.index_path.exists())
        self.assertEqual(self.done, [])
        self.assertFalse(any(path.is_file() and not path.name.startswith("._") for path in self.destination.rglob("*")))

    def test_conversion_interrupts_cleanup_owned_stage_and_sidecar(self):
        for interruption in (RuntimeError("conversion failed"), KeyboardInterrupt(), SystemExit(3)):
            with self.subTest(interruption=type(interruption).__name__):
                self.route_exception = interruption
                with self.assertRaises(type(interruption)):
                    self.run_capture()
                self.assertEqual(self.visible_matching_notes(), [])
                self.assertFalse(any(path.is_file() and not path.name.startswith("._") for path in self.destination.rglob("*")))
                self.assertEqual(self.done, [])

    def test_postpublication_index_failure_preserves_complete_note(self):
        with patch("omd.capture.update_index", side_effect=OSError("index unavailable")):
            with self.assertRaises(OSError):
                self.run_capture()
        notes = self.visible_matching_notes()
        self.assertEqual([path.name for path in notes], ["Example title.md"])
        self.assertIn("## Full Content", notes[0].read_text(encoding="utf-8"))
        self.assertFalse(any(path.name.startswith(".omd-capture-") for path in self.destination.rglob("*")))
        self.assertEqual(self.done, [])

    def test_title_publication_failure_falls_back_to_visible_reserved_path(self):
        real_write = capture.write_atomic
        def fail_title(path, text, **kwargs):
            if Path(path).name == "Example title.md":
                raise PermissionError("unit title destination denied")
            return real_write(path, text, **kwargs)
        with patch("omd.capture.write_atomic", side_effect=fail_title):
            result = self.run_capture()
        self.assertFalse(result.output_path.name.startswith("."))
        self.assertNotEqual(result.output_path.name, "Example title.md")
        self.assertIn("## Full Content", result.output_path.read_text(encoding="utf-8"))
        manifest = json.loads(result.output_path.with_suffix(".omd.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["capture_id"], _manifest.capture_id_for(source=str(self.source), output_path=result.output_path))
        self.assertEqual(manifest["created_at"], CREATED)
        self.assertEqual(self.done, [str(result.output_path)])

    def test_successful_optional_polish_raw_sibling_uses_actual_final_stem(self):
        polished = "# Polished\n\nOrchid station polished synthetic text.\n"
        with patch("omd._polish_md.polish_markdown", return_value=polished):
            result = self.run_capture(polish_md=True)
        raw_path = result.output_path.with_name(result.output_path.stem + ".raw.md")
        self.assertEqual(raw_path.read_text(encoding="utf-8"), RAW)
        self.assertIn(polished, result.output_path.read_text(encoding="utf-8"))
        self.assertFalse(any(path.name.startswith(".omd-capture-") for path in self.destination.rglob("*")))

    def test_optional_polish_retains_legacy_visible_route_and_raw_failure_fallback(self):
        real_write = capture.write_atomic
        def fail_raw(path, text, **kwargs):
            if Path(path).name.endswith(".raw.md"):
                raise OSError("unit raw backup denied")
            return real_write(path, text, **kwargs)
        with patch("omd._polish_md.polish_markdown", return_value="# Polished\n\nChanged content.\n"), patch("omd.capture.write_atomic", side_effect=fail_raw):
            result = self.run_capture(polish_md=True)
        self.assertFalse(self.routes[0].name.startswith("."))
        self.assertIn(RAW, result.output_path.read_text(encoding="utf-8"))
        self.assertNotIn("Changed content.", result.output_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
