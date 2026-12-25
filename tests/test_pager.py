from __future__ import annotations

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from wynter.pager import Pager

ROWS, COLUMNS = 10, 40  # the text area is one row shorter: the status line takes one


class Screen(DummyOutput):
    def get_size(self) -> Size:
        return Size(rows=ROWS, columns=COLUMNS)


def page(text: str, keys: str, name: str = "file.txt") -> Pager:
    """Run the pager over ``text``, type ``keys``, then quit; returns its final state."""
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        pipe.send_text(keys + "q")
        pager = Pager(text, name)
        pager.run()
    return pager


def numbered(count: int) -> str:
    return "".join(f"line {n}\n" for n in range(1, count + 1))


def shown(pager: Pager) -> list[str]:
    """The text of the lines currently on screen."""
    count = min(pager.height, len(pager.lines) - pager.top)
    return [
        "".join(text for _, text, *_ in pager.render_line(pager.top + row)) for row in range(count)
    ]


def test_starts_at_the_top():
    pager = page(numbered(100), "")
    assert shown(pager) == [f"line {n}" for n in range(1, 10)]
    assert pager._status() == " file.txt  lines 1-9/100  9% "


@pytest.mark.parametrize(
    ("keys", "first_line"),
    [
        ("j", 2),
        ("jjjk", 3),
        ("\r", 2),
        (" ", 10),
        ("  b", 10),
        ("f", 10),
        ("d", 5),
        ("ddu", 5),
        ("G", 92),
        ("Gg", 1),
        (">", 92),
        ("k", 1),
        ("Gj ", 92),
        ("\x1b[B", 2),  # down arrow
        ("\x1b[6~", 10),  # page down
    ],
)
def test_movement(keys, first_line):
    assert shown(page(numbered(100), keys))[0] == f"line {first_line}"


def test_end_is_marked():
    pager = page(numbered(100), "G")
    assert shown(pager)[-1] == "line 100"
    assert pager._status() == " file.txt  lines 92-100/100  (END) "


def test_short_input_cannot_scroll():
    pager = page("only\ntwo\n", "jjj G")
    assert shown(pager) == ["only", "two"]
    assert pager._status() == " file.txt  lines 1-2/2  (END) "


def test_empty_input():
    pager = page("", "jG")
    assert shown(pager) == [""]


def test_wrapped_lines_take_several_rows():
    long = "x" * (COLUMNS * 3)  # three rows each
    pager = page("\n".join([long] * 10) + "\n", "")
    assert pager._fit(0, 1) == 3  # nine rows hold three wrapped lines
    assert page("\n".join([long] * 10) + "\n", " ").top == 3
    # The last screen still shows the final line in full.
    assert page("\n".join([long] * 10) + "\n", "G").top == 7


def test_search_forward_and_repeat():
    text = numbered(100).replace("line 30\n", "needle 30\n").replace("line 60\n", "needle 60\n")
    assert shown(page(text, "/needle\r"))[0] == "needle 30"
    assert shown(page(text, "/needle\rn"))[0] == "needle 60"
    assert shown(page(text, "/needle\rnN"))[0] == "needle 30"
    assert shown(page(text, "/needle\r/\r"))[0] == "needle 60"  # empty pattern repeats


def test_search_reports_failure():
    pager = page(numbered(100), "/absent\r")
    assert pager.top == 0
    assert pager._status() == " Pattern not found "
    assert page(numbered(100), "/line 5\rnnnnnnnnnnnnnn")._status() == " Pattern not found "
    assert page(numbered(100), "n")._status() == " No previous search pattern "
    assert "Invalid pattern" in page(numbered(100), "/(\r")._status()


def test_search_backward():
    text = numbered(100).replace("line 30\n", "needle 30\n").replace("line 60\n", "needle 60\n")
    assert shown(page(text, "G?needle\r"))[0] == "needle 60"
    assert shown(page(text, "G?needle\rn"))[0] == "needle 30"
    assert shown(page(text, "G?needle\rnN"))[0] == "needle 60"


def test_search_near_the_end_advances_past_a_clamped_screen():
    # Both hits are on the last screen, so the view cannot move; `n` must still progress.
    text = numbered(100).replace("line 95\n", "needle 95\n").replace("line 98\n", "needle 98\n")
    pager = page(text, "/needle\rn")
    assert pager.found == 97
    assert page(text, "/needle\rnn")._status() == " Pattern not found "


def test_search_can_be_cancelled():
    pager = page(numbered(100), "/abc\x7f\x7f\x7f\x7fj")
    assert pager.pattern is None
    assert pager.top == 1


def test_search_hits_are_highlighted():
    pager = page("a needle here\n", "/need.e\r")
    assert [
        (style.strip(), text) for style, text, *_ in pager.render_line(0) if "reverse" in style
    ] == [("reverse", char) for char in "needle"]


def test_ansi_colors_are_interpreted():
    pager = page("\x1b[31mred\x1b[0m plain\n", "/plain\r")
    assert shown(pager) == ["red plain"]
    assert pager.render_line(0)[0][0].strip() == "ansired"
    assert pager.found == 0


def test_tabs_and_carriage_returns():
    assert shown(page("a\tb\r\nc\r\n", "")) == ["a       b", "c"]


def test_help_and_message_clearing():
    assert page("x\n", "h")._status().startswith(" q quit")
    assert page("x\n", "hj")._status() == " file.txt  lines 1-1/1  (END) "


def test_less_builtin_copies_when_not_on_a_terminal(run, tmp_path):
    (tmp_path / "f.txt").write_bytes(b"one\ntwo\n")
    assert run("less f.txt").out == "one\ntwo\n"
    assert run("cat f.txt | less").out == "one\ntwo\n"
    assert run("less -R f.txt | wc -l").out == "2\n"
    assert run("less missing.txt").err.startswith("less: missing.txt: ")
    assert run("less a b").status == 2
