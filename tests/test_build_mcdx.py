"""The reverse converter (mcad2py/build_mcdx.py) on small hand-written inputs.

The fixtures' round trip covers what codegen writes; the small inputs pin the
shapes a review found it read wrongly or let through when it should refuse.
"""
import os
import re
import textwrap
from pathlib import Path

import pytest

from mcad2py import build_mcdx as p
from mcad2py import convert_file, ir
from mcad2py.cli import main
from mcad2py.emit.codegen import expr_to_str


def worksheet(text: str) -> str:
    return p.build(p.read_python(text))["mathcad/worksheet.xml"]


def test_early_return_inside_a_block_keeps_its_return():
    xml = worksheet(
        "def f(n):\n"
        "    for i in arange(0, n, 1):\n"
        "        if i == 3:\n"
        "            return i\n"
        "    return -1\n")
    # The return inside the if leaves the program; the last line is implicit.
    assert xml.count("<ml:return>") == 1
    assert "<ml:then><ml:program><ml:return>" in xml


def test_negative_base_of_a_power_keeps_its_group():
    xml = worksheet("x = (-2)**2\n")
    assert "<ml:pow /><ml:parens><ml:real>-2</ml:real></ml:parens>" in xml
    # ...and the forward printer brackets it again: -2**2 is -(2**2).
    node = ir.BinOp(op="pow", left=ir.Number("-2"), right=ir.Number("2"))
    assert expr_to_str(node) == "(-2)**2"


def test_only_codegens_scale_is_a_display_scale():
    assert "<ml:unitOverride><ml:placeholder />" in worksheet("y = 10\nprint(y / (2 + 3))\n")
    assert "<ml:unitOverride><ml:apply><ml:pow />" in worksheet(
        "y = 10\nprint(y / (10**-6))\n")


def test_an_echo_is_not_merged_across_a_comment():
    regions = p.read_python("z = 1\n# Note\nprint(z)\n")
    assert [type(r).__name__ for r in regions] == ["Define", "TextRegion", "Evaluate"]


@pytest.mark.parametrize("text", [
    "print(x, end='')\n",
    "@dec\ndef f(a):\n    return a\n",
    "def f(a, b=2):\n    return a\n",
    "def f(a, /, b):\n    return a\n",
    "f = lambda *a: a\n",
    "x = range_sum(j, lambda i: i**2)\n",
    "x = NamedTuple(1)\n",
    # second review
    "def f():\n    return 1\n",
    "f = lambda: 1\n",
    "x = summation(lambda i=1: i, 1, 5)\n",
    "def f(x):\n    # note\n    return x + 1\n",
    "x = Symbol('x')\nprint(simplify(x), end='')\n",
    "x = 1\nprint(disp(x, ureg.mm, ureg.m))\n",
    "x = element_of(3)\n",
    "a = 1\nx = cross(a)\n",
    "M = matrix([])\n",
    "def f(x):\n    if x > 0:\n        return\n    return 1\n",
    "42\nx = 1\n",
    "def f(x):\n    try:\n        return 1\n    except ValueError as e:\n        return 2\n",
    "x = 1\nprint(x)\ndef _residuals_x(_x):\n    x, = _x\n    return [x - (2)]\n"
    "x = solve_block(_residuals_x, [x])[0]\n",
    # third review: two names that become one, and a name that becomes none
    "x = 2\nx_ = 3\ny = x + x_\n",
    "alpha = 1\nα = 2\n",
    "f = lambda alpha, α: alpha - α\n",
    "_ = 1\n",
    "from math import pi as radius\nx = radius * 2\n",
    "import math as m\nx = 1\n",
    "from mcad2py.const import hbar as h\nx = h\n",
    "from mcad2py.runtime import *\nx = 1\n",
    "from sympy import pi\nx = pi\n",
    "x = (1 < 2) < 2\n",
    "x = '\\x00'\n",
    "x = '\\ud800'\n",
])
def test_refused(text):
    with pytest.raises((p.Refused, p.mb.Unsupported)):
        worksheet(text)


def test_malformed_input_is_an_error_not_a_traceback(tmp_path, capsys):
    src = tmp_path / "bad.py"
    # A plot's first line with no figure after it: the reader indexes past it.
    src.write_text("_domain_x = plot_domain(-10, 10)\n", encoding="utf-8")
    assert main(["build", str(src), "-o", str(tmp_path / "bad.mcdx")]) == 1
    assert "unsupported input shape" in capsys.readouterr().err
    assert not (tmp_path / "bad.mcdx").exists()


def test_jscript_strings_are_escaped():
    assert p._js_string('3/4" bolt\\x\nnext') == '"3/4\\" bolt\\\\x\\nnext"'


def test_status_note_needs_a_number():
    assert p._STATUS_NOTE.match("Mathcad status control: the message is for the value 1.")
    assert p._STATUS_NOTE.match("Mathcad status control: the message is for the value -2.5e3.")
    assert not p._STATUS_NOTE.match(
        "Mathcad status control: the message is for the value 1+2.")


def test_a_parameter_hides_a_constant_of_its_name():
    xml = worksheet("from mcad2py.const import g\ndef f(g):\n    return g + 1\n")
    assert 'labels="CONSTANT"' not in xml


def test_a_step_run_takes_only_its_own_writes():
    regions = p.read_python("_step = tuple(V)\nX = vec_set(None, 0, _step[0])\n"
                            "Y = vec_set(None, 0, _step[1])\n\nZ = vec_set(None, 0, 99)\n")
    assert [len(r.targets) for r in regions] == [2, 1]


def test_a_compound_operand_of_a_postfix_operator_is_grouped():
    xml = worksheet("import math\nx = 1\ny = math.factorial(x + 1)\nz = not (x and y)\n")
    assert "<ml:factorial /><ml:parens>" in xml
    assert "<ml:not /><ml:parens>" in xml


def test_a_conditional_operand_is_bracketed():
    node = ir.BinOp(op="add", left=ir.Number("1"), right=ir.Program(
        branches=[(ir.Name(py="c", original="c"), ir.Number("2")), (None, ir.Number("3"))]))
    assert expr_to_str(node) == "1 + (2 if c else 3)"


REFERENCES = sorted((Path(__file__).resolve().parents[1] / "references").glob("*.mcdx"))

# codegen's guard around a region whose cache holds an error. A built sheet has
# no cache, so its conversion has the bare statement.
_GUARD = re.compile(
    r"^# Mathcad reports an error here: .*\ntry:\n((?:    .*\n|\n)+?)"
    r"except Exception as _err:\n    print\('error:', _err\)\n", re.M)


def _comparable(text: str) -> list[str]:
    text = _GUARD.sub(lambda m: textwrap.dedent(m[1]), text)
    return [line for line in text.splitlines() if line.strip()]


@pytest.mark.parametrize("sheet", REFERENCES, ids=lambda f: f.stem)
def test_round_trip(sheet, tmp_path):
    """.mcdx -> .py -> .mcdx -> .py gives the same Python."""
    source = tmp_path / "sheet.py"
    first = convert_file(sheet, fmt="py")
    source.write_text(first, encoding="utf-8")
    built = tmp_path / sheet.name
    assert main(["build", str(source), "-o", str(built)]) == 0
    assert _comparable(convert_file(built, fmt="py")) == _comparable(first)


def test_build_keeps_an_existing_file_unless_forced(tmp_path, capsys):
    source, out = tmp_path / "sheet.py", tmp_path / "sheet.mcdx"
    source.write_text("x = 1\n", encoding="utf-8")
    out.write_bytes(b"original")
    assert main(["build", str(source), "-o", str(out)]) == 1
    assert "--force" in capsys.readouterr().err
    assert out.read_bytes() == b"original"
    assert main(["build", str(source), "-o", str(out), "--force"]) == 0
    assert "x = 1" in convert_file(out, fmt="py")


@pytest.mark.parametrize("source, output, message", [
    ("sheet.ipynb", "sheet.mcdx", "not a .py file"),
    ("sheet.py", "sheet.py", "must be a .mcdx file"),
    ("missing.py", "sheet.mcdx", "No such file"),
])
def test_build_reports_a_wrong_path(tmp_path, capsys, source, output, message):
    (tmp_path / "sheet.py").write_text("x = 1\n", encoding="utf-8")
    assert main(["build", str(tmp_path / source), "-o", str(tmp_path / output), "--force"]) == 1
    assert message in capsys.readouterr().err
    assert (tmp_path / "sheet.py").read_text(encoding="utf-8") == "x = 1\n"


@pytest.mark.parametrize("text, value", [
    ("a < b < 2", False), ("a < (b < 2)", False), ("a <= (b < 3)", True),
])
def test_grouped_comparisons_keep_their_value(tmp_path, text, value):
    source, out = tmp_path / "s.py", tmp_path / "s.mcdx"
    source.write_text(f"a = 1\nb = 2\nx = {text}\n", encoding="utf-8")
    assert main(["build", str(source), "-o", str(out)]) == 0
    namespace = {}
    exec(convert_file(out, fmt="py"), namespace)
    assert namespace["x"] is value


@pytest.mark.parametrize("text", [
    "x = '\\ud800'\n",
    "x = " + "1+" * 5000 + "1\n",
])
def test_a_refused_forced_build_keeps_the_old_file(tmp_path, capsys, text):
    source, out = tmp_path / "s.py", tmp_path / "s.mcdx"
    source.write_text(text, encoding="utf-8")
    out.write_bytes(b"original")
    assert main(["build", str(source), "-o", str(out), "--force"]) == 1
    assert capsys.readouterr().err.startswith("error: ")
    assert out.read_bytes() == b"original"


def test_a_failed_replace_keeps_the_old_file(tmp_path, monkeypatch):
    source, out = tmp_path / "s.py", tmp_path / "s.mcdx"
    source.write_text("x = 1\n", encoding="utf-8")
    out.write_bytes(b"original")

    def fail(*_):
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", fail)
    assert main(["build", str(source), "-o", str(out), "--force"]) == 1
    assert out.read_bytes() == b"original"
    assert sorted(f.name for f in tmp_path.iterdir()) == ["s.mcdx", "s.py"]


def test_a_file_that_appears_during_the_build_is_kept(tmp_path, monkeypatch):
    source, out = tmp_path / "s.py", tmp_path / "s.mcdx"
    source.write_text("x = 1\n", encoding="utf-8")
    build = p.build

    def build_while_another_program_writes(*args):
        out.write_bytes(b"theirs")
        return build(*args)

    monkeypatch.setattr(p, "build", build_while_another_program_writes)
    assert main(["build", str(source), "-o", str(out)]) == 1
    assert out.read_bytes() == b"theirs"
