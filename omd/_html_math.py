"""Guarded local HTML math conversion, preserving the existing converter elsewhere."""
from __future__ import annotations

import html
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import tempfile
import uuid


_MATH = re.compile(
    r"(?<!\\)(\$\$.*?(?<!\\)\$\$|\\\(.*?\\\)|\\\[.*?\\\]|"
    r"\$(?!\s|\$)(?:\\.|[^$\n\\])*?(?<!\s)(?<!\\)\$(?!\d|\$))",
    re.DOTALL,
)
_TEX_COMMENT = re.compile(r"(?<!\\)(?:\\\\)*%")


class _MathHTML(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [match.end() for match in re.finditer("\n", source)]
        self.edits: list[tuple[int, int, str]] = []
        self.restore: dict[str, str] = {}
        self.text_start: int | None = None
        self.text_end = 0
        self.skip = 0
        self.table_depth = 0

    def position(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def token(self, match: re.Match[str]) -> str:
        value = html.unescape(match.group())
        if self.table_depth and _TEX_COMMENT.search(value) and re.search(r"[\r\n]", value):
            # Restoring a meaningful comment newline would split the table
            # row. Keep this unsupported formula on the original converter
            # path rather than losing the surrounding cells.
            return match.group()
        stem = "OMDMATHTABLE" if self.table_depth else "OMDMATH"
        token = stem + uuid.uuid4().hex
        while token in self.source:
            token = stem + uuid.uuid4().hex
        self.restore[token] = value
        return token

    def flush(self) -> None:
        if self.text_start is not None:
            start, end = self.text_start, self.text_end
            raw = self.source[start:end]
            replaced = _MATH.sub(self.token, raw)
            if replaced != raw:
                self.edits.append((start, end, replaced))
            self.text_start = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.flush()
        if tag == "table":
            self.table_depth += 1
        if tag in {"pre", "code", "script", "style"}:
            self.skip += 1

    def handle_endtag(self, tag: str) -> None:
        self.flush()
        if tag == "table":
            self.table_depth = max(0, self.table_depth - 1)
        if tag in {"pre", "code", "script", "style"}:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data: str) -> None:
        if not self.skip:
            if self.text_start is None:
                self.text_start = self.position()
            self.text_end = self.position() + len(data)

    def handle_entityref(self, name: str) -> None:
        self.handle_data("&" + name + ";")

    def handle_charref(self, name: str) -> None:
        self.handle_data("&#" + name + ";")

    def handle_comment(self, data: str) -> None:
        self.flush()


def protect_math(source: str) -> tuple[str, dict[str, str]]:
    parser = _MathHTML(source)
    parser.feed(source)
    parser.close()
    parser.flush()
    for start, end, replacement in sorted(parser.edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source, parser.restore


def convert_local_html(target: str, bin_path: str) -> subprocess.CompletedProcess[str] | None:
    source = Path(target)
    if source.suffix.lower() not in {".html", ".htm", ".xhtml"}:
        return None
    try:
        text = source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    try:
        protected, restore = protect_math(text)
    except AssertionError as exc:
        # Older HTMLParser implementations reject malformed marked sections.
        # Optional math detection must not prevent the original converter from
        # handling that input; unrelated assertions must still surface.
        message = str(exc)
        if (
            message.startswith("unknown status keyword ")
            and message.endswith(" in marked section")
        ) or message.startswith("expected name token at "):
            return None
        raise
    if not restore:
        return None
    with tempfile.TemporaryDirectory(prefix="omd-math-") as directory:
        prepared = Path(directory) / "input.html"
        prepared.write_text(protected, encoding="utf-8")
        proc = subprocess.run([bin_path, str(prepared)], capture_output=True, text=True)
    if proc.returncode == 0:
        proc.stdout = restore_markdown(proc.stdout, restore)
    return proc


def restore_markdown(markdown: str, restore: dict[str, str]) -> str:
    for token, value in restore.items():
        # A placeholder may be inside a quote/list or a table. Keep the
        # converter's structural prefixes and cell escaping when restoring it.
        lines = markdown.split("\n")
        for index, line in enumerate(lines):
            if token in line:
                restored = value
                if restored.startswith(r"\[") and restored.endswith(r"\]"):
                    restored = "$$" + restored[2:-2] + "$$"
                elif restored.startswith(r"\(") and restored.endswith(r"\)"):
                    restored = "$" + restored[2:-2] + "$"
                # TeX treats ordinary physical line breaks as whitespace. A
                # single Markdown line keeps quote/list syntax out of MathJax
                # and prevents a leading + from becoming a nested list. Do
                # not join TeX comments: their terminating newline matters.
                if not _TEX_COMMENT.search(restored):
                    restored = re.sub(r"[ \t]*(?:\r?\n[ \t]*)+", " ", restored)
                prefix = re.match(r"(?:[ \t]+|> ?|(?:[*+-]|\d+[.)]) )*", line).group()
                body = line[len(prefix):]
                if token.startswith("OMDMATHTABLE") and body.startswith("|") and body.rstrip().endswith("|"):
                    # Markdown's table splitter consumes one slash before
                    # every pipe. Add that slash even for TeX's own \| so
                    # the formula retains its original command afterwards.
                    restored = restored.replace("|", r"\|")
                else:
                    # The token can follow prose on the same quote/list line.
                    # Every inserted line, including the line carrying its tail,
                    # needs that line's continuation prefix.
                    indent = re.sub(r"(?:[*+-]|\d+[.)]) ", lambda item: " " * len(item.group()), prefix)
                    restored = restored.replace("\n", "\n" + indent)
                lines[index] = line.replace(token, restored)
        markdown = "\n".join(lines)
    return markdown
