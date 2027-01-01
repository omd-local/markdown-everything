from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from omd._html_math import protect_math, restore_markdown


def test_math_in_table_is_protected_without_disabling_the_whole_document():
    source = (
        '<p>$x_1 + x_2 = 3$</p><table><tr><th>relation</th><th>value</th></tr>'
        '<tr><td>$a_1 | b_2$</td><td>5</td></tr></table>'
    )
    protected, restore = protect_math(source)
    assert len(restore) == 2
    assert '$x_1' not in protected and '$a_1' not in protected
    tokens = list(restore)
    output = restore_markdown(
        f'{tokens[0]}\n\n| relation | value |\n| --- | --- |\n| {tokens[1]} | 5 |\n',
        restore,
    )
    assert '$x_1 + x_2 = 3$' in output
    assert r'| $a_1 \| b_2$ | 5 |' in output


@pytest.mark.parametrize('backslashes', [0, 1, 2, 3, 4])
def test_table_math_adds_exactly_the_escape_consumed_by_the_table_splitter(backslashes):
    formula = '$a_1 ' + '\\' * backslashes + '| b_2$'
    output = restore_markdown('| OMDMATHTABLEtoken | 5 |\n', {'OMDMATHTABLEtoken': formula})
    assert output == '| $a_1 ' + '\\' * (backslashes + 1) + '| b_2$ | 5 |\n'


@pytest.mark.parametrize('prefix', ['> ', '* ', '   > ', '> * '])
def test_multiline_math_cannot_inject_quote_or_list_markers_into_tex(prefix):
    output = restore_markdown(
        prefix + 'LEAD TOKEN TAIL\n', {'TOKEN': '$$a_1\n+ b_2$$'},
    )
    assert output == prefix + 'LEAD $$a_1 + b_2$$ TAIL\n'


@pytest.mark.parametrize('formula', [
    '$$a_1 % keep this comment\n+ b_2$$',
    '$$a_1 % comment\n% another comment\n+ b_2$$',
])
def test_tex_comment_scope_is_not_changed_by_line_joining(formula):
    # A newline ending a TeX comment is meaningful. Keep the existing guarded
    # representation instead of silently commenting out the following line.
    output = restore_markdown('TOKEN\n', {'TOKEN': formula})
    assert output == formula + '\n'


@pytest.mark.parametrize(('formula', 'expected'), [
    ('$$a_1 \\\\\n+ b_2$$', r'$$a_1 \\ + b_2$$'),
    ('$$a_1 \\%\n+ b_2$$', r'$$a_1 \% + b_2$$'),
    ('$$a_1 \\\\% comment\n+ b_2$$', '$$a_1 \\\\% comment\n+ b_2$$'),
    ('\\[x_7 < y_8\n\n+ \\alpha_2\\]', r'$$x_7 < y_8 + \alpha_2$$'),
    (r'\(x_1\)', '$x_1$'),
])
def test_math_whitespace_does_not_remove_tex_commands_or_comment_boundaries(formula, expected):
    assert restore_markdown('TOKEN\n', {'TOKEN': formula}) == expected + '\n'


@pytest.mark.parametrize('operation', ['route', 'capture'])
@pytest.mark.parametrize('kind', ['table', 'quote', 'list', 'nested', 'list_in_quote', 'display'])
def test_native_fidelity_inputs_with_real_converter(tmp_path, monkeypatch, operation, kind):
    from omd import capture, cli

    executable = shutil.which('markitdown')
    if executable is None:
        pytest.skip('the optional external MarkItDown CLI is not installed')
    real_which = shutil.which
    monkeypatch.setattr(
        cli.shutil, 'which',
        lambda name: executable if name == 'markitdown' else real_which(name),
    )
    sources = {
        'table': '<table><tr><th>relation</th><th>value</th></tr><tr><td>$a_1 | b_2$</td><td>5</td></tr><tr><td>$c_3 \\| d_4$</td><td>6</td></tr></table>',
        'quote': '<blockquote><p>LEAD $$a_1\n+ b_2$$ TAIL</p></blockquote><p>OUTSIDE</p>',
        'list': '<ul><li>LEAD $$a_1\n+ b_2$$ TAIL</li><li>SIBLING</li></ul><p>OUTSIDE</p>',
        'nested': '<ol start="4"><li><p>LEAD</p><blockquote><p>QUOTE $$a_1\n+ b_2$$ TAIL</p></blockquote></li><li>SIBLING</li></ol><p>OUTSIDE</p>',
        'list_in_quote': '<blockquote><ul><li>LEAD $$a_1\n+ b_2$$ TAIL</li></ul><p>QUOTE_SUFFIX</p></blockquote><p>OUTSIDE</p>',
        'display': '<blockquote><p>LEAD \\[x_7 &lt; y_8\n\n+ \\alpha_2\\] TAIL</p></blockquote><p>OUTSIDE</p>',
    }
    source = tmp_path / (kind + '.html')
    original = sources[kind]
    source.write_text(original, encoding='utf-8')
    if operation == 'route':
        output = tmp_path / 'out.md'
        assert cli.route_markitdown(str(source), output) == 0
    else:
        result = capture.capture_one(str(source), tmp_path / 'vault', memory_cards=False, polish_md=False)
        assert result.return_code == 0
        output = result.output_path
    markdown = output.read_text(encoding='utf-8')
    if kind == 'table':
        assert r'| $a_1 \| b_2$ | 5 |' in markdown
        assert r'| $c_3 \\| d_4$ | 6 |' in markdown
    else:
        formula = r'$$x_7 < y_8 + \alpha_2$$' if kind == 'display' else '$$a_1 + b_2$$'
        assert formula + ' TAIL' in markdown
        assert '\n\nOUTSIDE' in markdown
        if kind in {'list', 'nested'}:
            assert re.search(r'\n(?:[*+-]|5\.) SIBLING', markdown)
        if kind == 'quote':
            assert '> LEAD $$a_1 + b_2$$ TAIL' in markdown
        if kind == 'nested':
            assert '\n   > QUOTE $$a_1 + b_2$$ TAIL' in markdown
        if kind == 'list_in_quote':
            assert '> * LEAD $$a_1 + b_2$$ TAIL' in markdown
            assert '\n> QUOTE\\_SUFFIX' in markdown
    assert 'OMDMATH' not in markdown
    assert source.read_text(encoding='utf-8') == original


@pytest.mark.parametrize('operation', ['route', 'capture'])
@pytest.mark.parametrize('kind', [
    'quoted_table', 'nested_table', 'comment_table', 'entity_comment_table',
    'named_comment_table', 'even_backslashes_comment_table', 'escaped_percent_table',
    'quoted_pipe_prose', 'table_inside_code',
])
def test_real_converter_keeps_table_context_separate_from_pipe_prose_and_code(
    tmp_path, monkeypatch, operation, kind,
):
    from omd import capture, cli

    executable = shutil.which('markitdown')
    if executable is None:
        pytest.skip('the optional external MarkItDown CLI is not installed')
    real_which = shutil.which
    monkeypatch.setattr(
        cli.shutil, 'which',
        lambda name: executable if name == 'markitdown' else real_which(name),
    )
    table = '<table><tr><th>relation</th><th>value</th></tr><tr><td>{}</td><td>5</td></tr></table>'
    sources = {
        'quoted_table': '<blockquote>' + table.format('$a_1 | b_2$') + '</blockquote>',
        'nested_table': '<ol start="4"><li><blockquote>' + table.format('$a_1 | b_2$') + '</blockquote></li><li>SIBLING</li></ol>',
        'comment_table': table.format('$$a_1 % comment\n+ b_2$$'),
        'entity_comment_table': table.format('$$a_1 &#37; comment\n+ b_2$$'),
        'named_comment_table': table.format('$$a_1 &percnt; comment\n+ b_2$$'),
        'even_backslashes_comment_table': table.format('$$a_1 \\\\% comment\n+ b_2$$'),
        'escaped_percent_table': table.format('$$a_1 \\%\n+ b_2$$'),
        'quoted_pipe_prose': '<blockquote><p>| $a_1 | b_2$ |</p></blockquote>',
        'table_inside_code': '<blockquote><pre><code>&lt;table&gt; $a_1 | b_2$ &lt;/table&gt;</code></pre></blockquote>',
    }
    original = sources[kind]
    source = tmp_path / (kind + '.html')
    source.write_text(original, encoding='utf-8')
    baseline = subprocess.run([executable, str(source)], capture_output=True, text=True)
    assert baseline.returncode == 0
    if operation == 'route':
        output = tmp_path / 'out.md'
        assert cli.route_markitdown(str(source), output) == 0
    else:
        result = capture.capture_one(str(source), tmp_path / 'vault', memory_cards=False, polish_md=False)
        assert result.return_code == 0
        output = result.output_path
    markdown = output.read_text(encoding='utf-8')
    if kind in {'quoted_table', 'nested_table'}:
        assert r'| $a_1 \| b_2$ | 5 |' in markdown
        if kind == 'nested_table':
            assert '\n5. SIBLING' in markdown
    elif 'comment_table' in kind:
        rows = [line for line in markdown.splitlines() if 'comment' in line and '| 5 |' in line]
        assert len(rows) == 1
        assert '+ b' in rows[0]
    elif kind == 'escaped_percent_table':
        assert r'| $$a_1 \% + b_2$$ | 5 |' in markdown
    elif kind == 'quoted_pipe_prose':
        assert '$a_1 | b_2$' in markdown
        assert r'$a_1 \| b_2$' not in markdown
    else:
        assert protect_math(original) == (original, {})
        assert baseline.stdout in markdown
    assert source.read_text(encoding='utf-8') == original
    assert 'OMDMATH' not in markdown
