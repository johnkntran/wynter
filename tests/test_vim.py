from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from wynter.vim import Editor

ESC = "\x1b"
QUIT = f"{ESC}ZQ"  # leaves whatever mode the keys ended in, then exits without saving


class Screen(DummyOutput):
    def get_size(self) -> Size:
        return Size(rows=12, columns=60)


@pytest.fixture
def edit(shell, tmp_path):
    """Open a file holding ``text`` in the editor, type ``keys``, and quit.

    Returns the editor, for inspecting its buffer, cursor and messages. The
    ``shell`` fixture gives it an empty home directory and working directory.
    """

    def edit(text: str | None, keys: str, name: str = "file.txt", probe=None) -> Editor:
        path = tmp_path / name
        if text is not None:
            path.write_bytes(text.encode())
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
            editor = Editor(name)
            if probe is None:
                pipe.send_text(keys + QUIT)
            else:
                # What is on screen can only be inspected between a render and
                # quitting, so pause before sending the quit keys.
                def finish() -> None:
                    editor.probed = probe(editor)
                    pipe.send_text(QUIT)

                pipe.send_text(keys)
                editor.app.pre_run_callables.append(
                    lambda: asyncio.get_running_loop().call_later(0.1, finish)
                )
            editor.run()
        return editor

    return edit


def text_after(edit, text: str, keys: str) -> str:
    return edit(text, keys).buffer.text


def cursor(editor: Editor) -> tuple[int, int]:
    document = editor.buffer.document
    return document.cursor_position_row + 1, document.cursor_position_col + 1


# -- the modal core (prompt_toolkit's Vi bindings, as wired into the editor) ------


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("x", "ne two three\nsecond line"),
        ("dw", "two three\nsecond line"),
        ("d2w", "three\nsecond line"),
        ("dd", "second line"),
        ("2dd", ""),
        ("wD", "one \nsecond line"),
        ("cwONE" + ESC, "ONE two three\nsecond line"),
        ("wciwTWO" + ESC, "one TWO three\nsecond line"),
        ("A!" + ESC, "one two three!\nsecond line"),
        ("I> " + ESC, "> one two three\nsecond line"),
        ("onew" + ESC, "one two three\nnew\nsecond line"),
        ("yyp", "one two three\none two three\nsecond line"),
        ("yyjp", "one two three\nsecond line\none two three"),
        ("J", "one two three second line"),
        ("rX", "Xne two three\nsecond line"),
        ("~~", "ONe two three\nsecond line"),
        ("wgUiw", "one TWO three\nsecond line"),
        ("$x", "one two thre\nsecond line"),
        ("Gdd", "one two three"),
        ("jddggP", "second line\none two three"),
        ("fwx", "one to three\nsecond line"),
        ("wvex", "one  three\nsecond line"),
        ("Vjd", ""),
        ("V2Gd", ""),
        ("vjy$p", "one two threeone two three\ns\nsecond line"),
        ("qaA." + ESC + "jq@a", "one two three.\nsecond line."),
    ],
)
def test_normal_mode_editing(edit, keys, expected):
    assert text_after(edit, "one two three\nsecond line\n", keys) == expected


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("f(ci(x" + ESC, "call(x) 'quoted' [1]"),
        ("f(da(", "call 'quoted' [1]"),
        ("f'ci'new" + ESC, "call(a, b) 'new' [1]"),
        ("f[di[", "call(a, b) 'quoted' []"),
        ("f(%x", "call(a, b 'quoted' [1]"),
    ],
)
def test_text_objects(edit, keys, expected):
    assert text_after(edit, "call(a, b) 'quoted' [1]\n", keys) == expected


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ('ci"x' + ESC, 'say "x" and \'bye\' ""'),  # before the string: takes the next one
        ('f"ci"x' + ESC, 'say "x" and \'bye\' ""'),  # on the opening quote
        ('fici"x' + ESC, 'say "x" and \'bye\' ""'),  # inside
        ('fi;ci"x' + ESC, 'say "x" and \'bye\' ""'),  # on the closing quote
        ("fnci'x" + ESC, 'say "hi" and \'x\' ""'),
        ('da"', "say and 'bye' \"\""),
        ('fidi"', 'say "" and \'bye\' ""'),
        ('$ci"x' + ESC, 'say "hi" and \'bye\' "x"'),  # an empty string can be filled
        ("fbyi'P", 'say "hi" and \'byebye\' ""'),
        ("fbvi'd", 'say "hi" and \'\' ""'),
    ],
)
def test_quoted_strings(edit, keys, expected):
    assert text_after(edit, 'say "hi" and \'bye\' ""\n', keys) == expected


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ('"ayyj"ap', "one\ntwo\none\nthree"),
        ('"ayyjyy"apjp', "one\ntwo\none\nthree\ntwo"),  # named and unnamed registers differ
        ('"ayyjp', "one\ntwo\none\nthree"),  # the unnamed register follows the last yank
        ('"addp"aP', "two\none\none\nthree"),
        ('"ayiwj"bdd"ap"bp', "one\ntonehree\ntwo"),  # two registers, charwise and linewise
        ('yyj"_ddp', "one\nthree\none"),  # the black hole register keeps the yank intact
        ('"zp', "one\ntwo\nthree"),  # an empty register pastes nothing
        ('Vj"ay"aP', "one\ntwo\none\ntwo\nthree"),
        ('"add.', "three"),
    ],
)
def test_registers(edit, keys, expected):
    assert text_after(edit, "one\ntwo\nthree\n", keys) == expected


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("wviwd", "one  three"),
        ("wvawd", "one three"),
        ("wyiwP", "one twotwo three"),
        ("wlyiwP", "one twotwo three"),  # the cursor returns to the start of the yank
        ("wybP", "one one two three"),
        ("$vbbyP", "one two threetwo three"),
        ("wcwX" + ESC, "one X three"),
        ("wlcwX" + ESC, "one tX three"),
        ("c2wX" + ESC, "X three"),
        ("elcwX" + ESC, "oneXtwo three"),  # on white space, cw takes just the space
        ("wc$X" + ESC, "one X"),
    ],
)
def test_word_commands_match_vim(edit, keys, expected):
    assert text_after(edit, "one two three\n", keys) == expected


PROSE = "alpha beta, gamma (delta [x] <tag>).\n\nsecond para line one\nline two\n\nlast\n"


@pytest.mark.parametrize(
    ("keys", "expected_first_line"),
    [
        ("wwgex", "alpha bet, gamma (delta [x] <tag>)."),
        ("WWx", "alpha beta, amma (delta [x] <tag>)."),
        ("fmBx", "alpha beta, amma (delta [x] <tag>)."),
        ("tgx", "alpha beta,gamma (delta [x] <tag>)."),
        ("$Fax", "alpha beta, gamma (delta [x] <tg>)."),
        ("$Tax", "alpha beta, gamma (delta [x] <ta>)."),
        ("fa;x", "alpha bet, gamma (delta [x] <tag>)."),
        ("fa;;,x", "alpha bet, gamma (delta [x] <tag>)."),
        ("f(lyi(P", "alpha beta, gamma (delta [x] <tag>delta [x] <tag>)."),
        ("f[di[", "alpha beta, gamma (delta [] <tag>)."),
        ("f<da<", "alpha beta, gamma (delta [x] )."),
        ("f(dab", "alpha beta, gamma ."),
        ("wdaw", "alpha, gamma (delta [x] <tag>)."),  # no space follows: takes the one before
        ("daw", "beta, gamma (delta [x] <tag>)."),
        ("fgdaw", "alpha beta, (delta [x] <tag>)."),
        ("f daw", "alpha, gamma (delta [x] <tag>)."),  # on white space: it and the next word
        ("wdaW", "alpha gamma (delta [x] <tag>)."),
        ("wdiw", "alpha , gamma (delta [x] <tag>)."),
        ("wdW", "alpha gamma (delta [x] <tag>)."),
        ("wguiwgUiw", "alpha BETA, gamma (delta [x] <tag>)."),
        ("g~iw", "ALPHA beta, gamma (delta [x] <tag>)."),
        ("wsX" + ESC, "alpha Xeta, gamma (delta [x] <tag>)."),
        ("wCX" + ESC, "alpha X"),
        ("SX" + ESC, "X"),
        ("wX", "alphabeta, gamma (delta [x] <tag>)."),
        ("wRXY" + ESC, "alpha XYta, gamma (delta [x] <tag>)."),
        ("yiwwP", "alpha alphabeta, gamma (delta [x] <tag>)."),
        ("3|x", "alha beta, gamma (delta [x] <tag>)."),
        ("w3~", "alpha BETa, gamma (delta [x] <tag>)."),
        ("wgUiwx", "alpha ETA, gamma (delta [x] <tag>)."),  # the cursor stays at the start
        ("wv3ld", "alpha , gamma (delta [x] <tag>)."),
        ("wvtmc-" + ESC, "alpha -mma (delta [x] <tag>)."),
        ("Otop" + ESC + "j0x", "lpha beta, gamma (delta [x] <tag>)."),
        ("i\x17x" + ESC, "xalpha beta, gamma (delta [x] <tag>)."),
        ("A one two\x17" + ESC, "alpha beta, gamma (delta [x] <tag>). one "),
    ],
)
def test_more_normal_mode_commands(edit, keys, expected_first_line):
    lines = text_after(edit, PROSE, keys).split("\n")
    assert expected_first_line in lines[:2]


@pytest.mark.parametrize(
    ("keys", "position"),
    [
        ("}", (2, 1)),
        ("}}", (5, 1)),
        ("G{", (5, 1)),
        ("G{{", (2, 1)),
        ("+", (2, 1)),
        ("jj-", (2, 1)),
        ("L", (6, 1)),
        ("LH", (1, 1)),
        ("M", (3, 1)),
        ("f(%", (1, 35)),
        ("f[%", (1, 28)),
        ("jjw^", (3, 1)),
        ("jj$", (3, 20)),
        ("jj$k", (2, 1)),  # the cursor column is clamped on a shorter line
        ("jj$kj", (3, 20)),  # ... and remembered when a longer line follows
        ("\x04", (6, 1)),  # Ctrl+D scrolls half a screen: five of the ten rows
        ("G\x15", (1, 1)),
    ],
)
def test_more_motions(edit, keys, position):
    assert cursor(edit(PROSE, keys)) == position


def test_paragraphs(edit):
    first = "alpha beta, gamma (delta [x] <tag>)."
    assert text_after(edit, PROSE, "jjdap") == f"{first}\n\nlast"
    assert text_after(edit, PROSE, "jjjdip") == f"{first}\n\n\nlast"
    assert text_after(edit, PROSE, "Gdap") == f"{first}\n\nsecond para line one\nline two"
    assert text_after(edit, PROSE, "jjyapGp").endswith("last\nsecond para line one\nline two\n")
    assert text_after(edit, PROSE, "jjvipd") == f"{first}\n\n\nlast"
    assert text_after(edit, PROSE, "jj>ip").split("\n")[2:4] == [
        "    second para line one",
        "    line two",
    ]


def test_reflowing_text(edit):
    long = ("word " * 30).strip()
    wrapped = text_after(edit, f"{long}\nshort\n\nnext para\n", "gqap").split("\n")
    assert all(len(line) <= 80 for line in wrapped)
    assert " ".join(wrapped[:2]) == f"{long} short"
    assert wrapped[2:] == ["", "next para"]  # the blank line and what follows are untouched

    assert text_after(edit, f"{long}\nshort\n", "gqq").split("\n")[-1] == "short"
    assert text_after(edit, "a\nb\n\nc\nd\n", "gqG") == "a b\n\nc d"


def test_visual_block(edit):
    assert text_after(edit, "a\nb\nc\n", "\x16jjIx" + ESC) == "xa\nxb\nxc"
    assert text_after(edit, "abc\ndef\nghi\n", "l\x16jd") == "ac\ndf\nghi"
    assert text_after(edit, "abc\ndef\nghi\n", "\x16jld") == "c\nf\nghi"
    assert text_after(edit, "abc\ndef\nghi\n", "l\x16jlx") == "a\nd\nghi"
    assert text_after(edit, "abc\ndef\nghi\n", "\x16jly$p") == "abcab\ndefde\nghi"


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("jdG", "one"),
        ("jdj", "one"),
        ("GVkd", "one"),
        ("GVkx", "one"),
        ("Gdk", "one"),
        ("dG", ""),
        ("jdk", "three"),  # in the middle nothing special happens
        ("jdd", "one\nthree"),
        ("jcjX" + ESC, "one\nX"),
        ("cjX" + ESC, "X\nthree"),
        ("jcipX" + ESC, "X"),
        ("jVcX" + ESC, "one\nX\nthree"),
        ("jVsX" + ESC, "one\nX\nthree"),
        ("GVcX" + ESC, "one\ntwo\nX"),
        ("jVjdu", "one\ntwo\nthree"),
    ],
)
def test_whole_line_deletes_and_changes(edit, keys, expected):
    assert text_after(edit, "one\ntwo\nthree\n", keys) == expected


def test_deleting_the_last_line_keeps_an_empty_line_before_it(edit):
    assert text_after(edit, "a\n\nb\n", "Gdd") == "a\n"
    assert text_after(edit, "a\n\nb\n", "GVd") == "a\n"
    assert cursor(edit("one\n  two\nthree\n", "GVd")) == (2, 3)


def test_visual_mode_operators(edit):
    assert text_after(edit, "one\ntwo\n", "vjJ") == "one two"
    assert text_after(edit, "a b\n", "gUU") == "A B"
    assert text_after(edit, "one two\n", "vecX" + ESC) == "X two"
    assert text_after(edit, "one\ntwo\nthree\n", "VjcX" + ESC) == "X\nthree"
    assert text_after(edit, "one two\n", 'wve"ayb"aP') == "twoone two"


def test_visual_yank_returns_to_the_start_of_the_selection(edit):
    assert cursor(edit("one\ntwo\nthree\n", "jVjy")) == (2, 1)
    assert cursor(edit("one\ntwo\nthree\n", "GVky")) == (2, 1)
    assert text_after(edit, "one\ntwo\nthree\n", "Vjyp") == "one\none\ntwo\ntwo\nthree"


@pytest.mark.parametrize(
    ("keys", "position"),
    [
        ("", (1, 1)),
        ("l", (1, 2)),
        ("w", (1, 5)),
        ("$", (1, 13)),
        ("j", (2, 1)),
        ("G", (3, 1)),
        ("Ggg", (1, 1)),
        ("2G", (2, 1)),
        ("99G", (3, 1)),
        ("G2gg", (2, 1)),
        ("G$", (3, 4)),
        ("jw0", (2, 1)),
        ("3l2j", (3, 4)),
    ],
)
def test_motions(edit, keys, position):
    assert cursor(edit("one two three\nsecond line\nlast\n", keys)) == position


def test_mode_line(edit, tmp_path):
    (tmp_path / "f.txt").write_text("text\n")
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        editor = Editor("f.txt")

        def mode() -> str:
            return "".join(part for _, part in editor._message_line()).strip()

        modes = []
        editor.app.key_processor.after_key_press += lambda _: modes.append(mode())
        pipe.send_text(f"ix{ESC}vV{ESC}Rx{ESC}qa{ESC}q:q!\r")
        editor.run()
    assert modes[0] == "-- INSERT --"
    assert "-- VISUAL --" in modes and "-- VISUAL LINE --" in modes and "-- REPLACE --" in modes
    assert "recording @a" in modes


# -- files ------------------------------------------------------------------------


def test_open_reports_size_and_write_saves(edit, tmp_path):
    editor = edit("one\ntwo\n", "")
    assert editor.message == '"file.txt" 2L, 8B'
    assert not editor.modified

    editor = edit("one\ntwo\n", "x:w\r")
    assert editor.message == '"file.txt" 2L, 7B written'
    assert (tmp_path / "file.txt").read_bytes() == b"ne\ntwo\n"
    assert not editor.modified


def test_new_file(edit, tmp_path):
    editor = edit(None, "")
    assert editor.message == '"file.txt" [New]'
    assert not (tmp_path / "file.txt").exists()

    edit(None, "ihello" + ESC + ":wq\r")
    assert (tmp_path / "file.txt").read_bytes() == b"hello\n"


def test_empty_buffer_writes_an_empty_file(edit, tmp_path):
    edit("gone\n", "dd:w\r")
    assert (tmp_path / "file.txt").read_bytes() == b""


def test_final_newline_is_added(edit, tmp_path):
    edit("no newline at end", "x:w\r")
    assert (tmp_path / "file.txt").read_bytes() == b"o newline at end\n"


def test_crlf_files_keep_their_line_endings(edit, tmp_path):
    editor = edit("one\r\ntwo\r\n", "x:w\r")
    assert editor.options.fileformat == "dos"
    assert editor.buffer.text == "ne\ntwo"
    assert (tmp_path / "file.txt").read_bytes() == b"ne\r\ntwo\r\n"

    edit("one\r\ntwo\r\n", ":set ff=unix\r:w\r")
    assert (tmp_path / "file.txt").read_bytes() == b"one\ntwo\n"


def test_bytes_that_are_not_utf8_survive(edit, tmp_path):
    (tmp_path / "raw.txt").write_bytes(b"caf\xe9 one\nline\n")
    edit(None, "$x:w\r", name="raw.txt")
    assert (tmp_path / "raw.txt").read_bytes() == b"caf\xe9 on\nline\n"


def test_quit_refuses_to_lose_changes(edit, tmp_path):
    editor = edit("one\n", "x:q\r")
    assert editor.message == "E37: No write since last change (add ! to override)"
    assert editor.message_is_error
    assert (tmp_path / "file.txt").read_bytes() == b"one\n"


@pytest.mark.parametrize("keys", [":wq\r", ":x\r", "ZZ", ":w\r:q\r", ":wqa\r", ":xa\r"])
def test_ways_to_save_and_quit(edit, tmp_path, keys):
    edit("one\n", "x" + keys + "ihidden" + ESC + ":w\r")  # keys after quitting are never read
    assert (tmp_path / "file.txt").read_bytes() == b"ne\n"


@pytest.mark.parametrize("keys", [":q!\r", "ZQ", ":qa!\r"])
def test_ways_to_quit_without_saving(edit, tmp_path, keys):
    edit("one\n", "x" + keys + ":w\r")
    assert (tmp_path / "file.txt").read_bytes() == b"one\n"


def test_exit_does_not_rewrite_an_unchanged_file(edit, tmp_path):
    edit("one", ":x\r")
    assert (tmp_path / "file.txt").read_bytes() == b"one"  # still no final newline


def test_write_to_another_name(edit, tmp_path):
    editor = edit("one\n", "x:w copy.txt\r")
    assert (tmp_path / "copy.txt").read_bytes() == b"ne\n"
    assert (tmp_path / "file.txt").read_bytes() == b"one\n"
    assert editor.modified  # the buffer's own file is still unsaved


def test_write_without_a_name(shell, tmp_path):
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        editor = Editor()
        pipe.send_text(f"ihi{ESC}:w\r:w named.txt\r:q\r")
        editor.run()
    assert (tmp_path / "named.txt").read_bytes() == b"hi\n"
    assert editor.path == "named.txt"


def test_write_failure_is_reported(edit):
    editor = edit("one\n", ":w missing-dir/x.txt\r")
    assert editor.message.startswith("E: missing-dir/x.txt: ")
    assert editor.message_is_error


def test_edit_another_file(edit, tmp_path):
    (tmp_path / "other.txt").write_text("other\n")
    editor = edit("one\n", ":e other.txt\r")
    assert editor.buffer.text == "other"
    assert editor.path == "other.txt"

    editor = edit("one\n", "x:e other.txt\r")
    assert editor.message.startswith("E37")
    assert editor.path == "file.txt"

    assert edit("one\n", "x:e! other.txt\r").buffer.text == "other"
    assert edit("one\n", "x:e!\r").buffer.text == "one"  # reload, discarding the change


def test_opening_a_directory_reports_an_error(edit, tmp_path):
    (tmp_path / "folder").mkdir()
    editor = edit(None, "", name="folder")
    assert editor.message.startswith("E: ")
    assert editor.buffer.text == ""


# -- undo, redo and repeat ----------------------------------------------------------


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("xu", "one two"),
        ("xxxu", "e two"),
        ("xxxuu", "ne two"),
        ("xxxuuu", "one two"),
        ("ddu", "one two"),
        ("ihello " + ESC + "u", "one two"),
        # One visit to insert mode is one undo step, however it was typed.
        ("ihelp\x7flo \rthere" + ESC + "u", "one two"),
        ("Aone" + ESC + "Atwo" + ESC + "u", "one twoone"),
        ("cwx" + ESC + "u", "one two"),
        (":s/one/1/\ru", "one two"),
        ("xu\x12", "ne two"),
        ("xxuu\x12\x12", "e two"),
        ("xu\x12u", "one two"),
        # Moving around after an undo keeps the redo history.
        ("xulw/t\rn:set nu\r\x12", "ne two"),
    ],
)
def test_undo_and_redo(edit, keys, expected):
    assert text_after(edit, "one two\n", keys) == expected


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("x.", "d e f\nline 2\nline 3\nline 4"),
        ("x..", " e f\nline 2\nline 3\nline 4"),
        ("dw.", "e f\nline 2\nline 3\nline 4"),
        ("dd.", "line 3\nline 4"),
        ("dd..", "line 4"),
        ("2x.", "e f\nline 2\nline 3\nline 4"),
        ("x3.", "e f\nline 2\nline 3\nline 4"),  # a count on `.` replaces the original count
        ("2x3.", " f\nline 2\nline 3\nline 4"),
        ("A;" + ESC + "j.", "c d e f;\nline 2;\nline 3\nline 4"),
        ("cwX" + ESC + "w.w.", "X X X f\nline 2\nline 3\nline 4"),
        ("ix" + ESC + ".", "xxc d e f\nline 2\nline 3\nline 4"),
        ("jciwrow" + ESC + "j.", "c d e f\nrow 2\nrow 3\nline 4"),
        ("jrLj.j.", "c d e f\nLine 2\nLine 3\nLine 4"),
        ("ylw.", "c d e f\nline 2\nline 3\nline 4"),  # nothing to repeat: yank is not a change
        ("xu.", " d e f\nline 2\nline 3\nline 4"),  # `.` repeats the x, not the undo
        ("xj:s/line/row/\rgg.", "d e f\nrow 2\nline 3\nline 4"),  # nor an Ex command
    ],
)
def test_dot_repeat(edit, keys, expected):
    assert text_after(edit, "c d e f\nline 2\nline 3\nline 4\n", keys) == expected


def test_repeated_change_is_one_undo_step(edit):
    assert text_after(edit, "a b c\n", "cwxyz" + ESC + "w.u") == "xyz b c"


# -- search ---------------------------------------------------------------------------

POEM = "The quick brown fox\njumps over the lazy dog\nthe end of the Fox\n"


@pytest.mark.parametrize(
    ("keys", "position"),
    [
        ("/the\r", (2, 12)),
        ("/the\rn", (3, 1)),
        ("/the\rnn", (3, 12)),
        ("/the\rnnn", (2, 12)),  # wraps around
        ("/the\rN", (3, 12)),
        ("/the\rnN", (2, 12)),
        ("G?the\r", (2, 12)),
        ("G?the\rn", (3, 12)),  # wraps backward
        ("G?the\rN", (3, 1)),
        ("/the\r2n", (3, 12)),
        ("/o[xg]\r", (1, 18)),
        ("/lazy\\|brown\r", (1, 11)),
        ("/\\(over\\|end\\) \r", (2, 7)),
        ("/o\\+\r", (1, 13)),
        ("/\\vf(o|O)x\r", (1, 17)),
        ("/(quick)\r", (1, 1)),  # bare parentheses are literal: no match, no move
        ("/^the\r", (3, 1)),
        ("/dog$\r", (2, 21)),
        ("/\\<over\\>\r", (2, 7)),
        ("/fox\rn", (1, 17)),
        ("/fox\\c\rn", (3, 16)),
        ("/the\r/\r", (3, 1)),  # an empty pattern repeats the search
        ("ww*", (1, 11)),  # the only "brown": stays put
        ("jww*", (3, 1)),
        ("G#", (2, 12)),
    ],
)
def test_search(edit, keys, position):
    assert cursor(edit(POEM, keys)) == position


def test_search_case_options(edit):
    assert cursor(edit(POEM, ":set ic\r/fox\rn")) == (3, 16)
    assert cursor(edit(POEM, ":set ic scs\r/Fox\r")) == (3, 16)
    assert cursor(edit(POEM, ":set ic scs\r/fox\rn")) == (3, 16)
    assert cursor(edit(POEM, ":set ic\r/fox\\C\rn")) == (1, 17)


def test_search_messages(edit):
    assert edit(POEM, "/absent\r").message == "E486: Pattern not found: absent"
    assert edit(POEM, "n").message == "E35: No previous regular expression"
    assert edit(POEM, "/\\(\r").message.startswith("E383: Invalid search string: \\(")
    assert edit(POEM, "/the\rnnn").message == "search hit BOTTOM, continuing at TOP"
    assert edit(POEM, "?lazy\r").message == "search hit TOP, continuing at BOTTOM"
    assert edit("   \n", "*").message == "E348: No string under cursor"


def test_search_can_be_cancelled(edit):
    editor = edit(POEM, "/the" + ESC)
    assert cursor(editor) == (1, 1)
    assert editor.search.regex is None
    assert cursor(edit(POEM, "/a\x7f\x7fj")) == (2, 1)  # backspacing past the start cancels


def test_search_highlighting(edit):
    def highlighted(editor: Editor, line: str) -> str:
        from prompt_toolkit.layout.processors import TransformationInput

        from wynter.vim.search import SearchHighlight

        fragments = (
            SearchHighlight(editor)
            .apply_transformation(
                TransformationInput(
                    None, editor.buffer.document, 0, lambda i: i, [("", line)], 60, 12
                )
            )
            .fragments
        )
        return "".join(text for style, text, *_ in fragments if "class:search" in style)

    assert highlighted(edit(POEM, "/the\r"), "the other") == ""  # hlsearch is off by default
    assert highlighted(edit(POEM, ":set hls\r/the\r"), "the other") == "thethe"
    assert highlighted(edit(POEM, ":set hls\r/the\r:noh\r"), "the other") == ""
    assert highlighted(edit(POEM, ":set hls\r/the\r:noh\rn"), "the other") == "thethe"


# -- Ex commands ------------------------------------------------------------------------

LINES = "a1 a2 a3\nb1 a2\nc1\nd1 a4\n"


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("s/a/X/", "X1 a2 a3\nb1 a2\nc1\nd1 a4"),
        ("s/a/X/g", "X1 X2 X3\nb1 a2\nc1\nd1 a4"),
        ("%s/a/X/", "X1 a2 a3\nb1 X2\nc1\nd1 X4"),
        ("%s/a/X/g", "X1 X2 X3\nb1 X2\nc1\nd1 X4"),
        ("2,3s/[bc]/X/", "a1 a2 a3\nX1 a2\nX1\nd1 a4"),
        ("2s/a/X", "a1 a2 a3\nb1 X2\nc1\nd1 a4"),
        (".,+1s/1/X/", "aX a2 a3\nbX a2\nc1\nd1 a4"),
        ("$s/d/X/", "a1 a2 a3\nb1 a2\nc1\nX1 a4"),
        ("3,$s/1/X/", "a1 a2 a3\nb1 a2\ncX\ndX a4"),
        ("%s/A/X/gi", "X1 X2 X3\nb1 X2\nc1\nd1 X4"),
        ("%s/a\\d/<&>/", "<a1> a2 a3\nb1 <a2>\nc1\nd1 <a4>"),
        ("%s/\\(\\w\\)\\(\\d\\)/\\2\\1/", "1a a2 a3\n1b a2\n1c\n1d a4"),
        ("%s/\\v(\\w)(\\d)/\\2\\1/", "1a a2 a3\n1b a2\n1c\n1d a4"),
        ("%s/a1\\|c1/X/", "X a2 a3\nb1 a2\nX\nd1 a4"),
        ("s/a\\d\\+ \\?/_/g", "___\nb1 a2\nc1\nd1 a4"),
        ("s#a1#/x/#", "/x/ a2 a3\nb1 a2\nc1\nd1 a4"),
        ("s/a1/x\\/y/", "x/y a2 a3\nb1 a2\nc1\nd1 a4"),
        ("s/a1 /\\&\\t/", "&\ta2 a3\nb1 a2\nc1\nd1 a4"),
        ("s/ /\\r/g", "a1\na2\na3\nb1 a2\nc1\nd1 a4"),
        ("s/a\\d //g", "a3\nb1 a2\nc1\nd1 a4"),
        ("substitute/a1/X/", "X1 a2 a3\nb1 a2\nc1\nd1 a4".replace("X1", "X")),
    ],
)
def test_substitute(edit, command, expected):
    assert text_after(edit, LINES, f":{command}\r") == expected


def test_substitute_details(edit):
    editor = edit(LINES, ":%s/a/X/g\r")
    assert editor.message == "5 substitutions on 3 lines"
    assert cursor(editor) == (4, 1)  # the cursor lands on the last changed line

    assert edit(LINES, ":s/zzz/X/\r").message == "E486: Pattern not found: zzz"
    assert edit(LINES, ":s/a/X/c\r").message == "E488: Trailing characters: c"
    assert edit(LINES, ":s/a/\\1/\r").message == "E65: Illegal back reference"
    assert edit(LINES, ":s/(a/X/\r").message == "E486: Pattern not found: (a"  # ( is literal
    assert edit(LINES, ":s\r").message == "E35: No previous regular expression"
    assert edit(LINES, ":s|a|b|\r").message.startswith("E146")
    # The pattern becomes the search pattern; an empty one reuses the last search.
    assert cursor(edit(LINES, ":s/a2/X/\rn")) == (2, 4)
    assert text_after(edit, LINES, "/a2\r:s//X/\r") == "a1 X a3\nb1 a2\nc1\nd1 a4"
    # A bare :s repeats the previous substitution on the current line.
    assert text_after(edit, LINES, ":s/a/X/\rj:s\r") == "X1 a2 a3\nb1 X2\nc1\nd1 a4"


def test_substitute_over_a_visual_selection(edit):
    editor = edit(LINES, "jVj:s/1/X/\r")
    assert editor.buffer.text == "a1 a2 a3\nbX a2\ncX\nd1 a4"
    assert editor.visual_range == (1, 2)
    assert edit(LINES, ":'<,'>d\r").message == "E20: Mark not set"


@pytest.mark.parametrize(
    ("command", "expected", "position"),
    [
        ("d", "b1 a2\nc1\nd1 a4", (1, 1)),
        ("2,3d", "a1 a2 a3\nd1 a4", (2, 1)),
        ("%d", "", (1, 1)),
        ("3,$d", "a1 a2 a3\nb1 a2", (2, 1)),
        ("3", LINES.rstrip("\n"), (3, 1)),
        ("$", LINES.rstrip("\n"), (4, 1)),
        ("99", LINES.rstrip("\n"), (4, 1)),
        ("0", LINES.rstrip("\n"), (1, 1)),
        ("+2", LINES.rstrip("\n"), (3, 1)),
        ("$-1", LINES.rstrip("\n"), (3, 1)),
    ],
)
def test_ranges_delete_and_line_jumps(edit, command, expected, position):
    editor = edit(LINES, f":{command}\r")
    assert editor.buffer.text == expected
    assert cursor(editor) == position


def test_deleted_lines_can_be_pasted(edit):
    assert text_after(edit, LINES, ":1,2d\rp") == "c1\na1 a2 a3\nb1 a2\nd1 a4"
    assert edit(LINES, ":%d\r").message == "4 fewer lines"


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("frobnicate", "E492: Not an editor command: frobnicate"),
        ("5,9d", "E16: Invalid range"),
        ("2,3w", "E481: No range allowed"),
        ("set nope", "E518: Unknown option: nope"),
        ("set ts=x", "E521: Number required after =: ts=x"),
        ("set ts=0", "E521: Number required after =: ts=0"),
        ("set nu=1", "E474: Invalid argument: nu=1"),
        ("set ff=mac", "E474: Invalid argument: ff=mac"),
        ("set ts?", "  tabstop=8"),
        ("set sw", "  shiftwidth=4"),
        ("set et?", "  expandtab"),
        ("set noet et?", "  noexpandtab"),
        ("set noet|", "E518: Unknown option: noet|"),
    ],
)
def test_command_messages(edit, command, message):
    assert edit(LINES, f":{command}\r").message == message


def test_set_options(edit):
    options = edit(LINES, ":set nu rnu ic scs hls nowrap noet ts=2 sw=3\r").options
    assert (options.number, options.relativenumber, options.ignorecase, options.smartcase) == (
        True,
        True,
        True,
        True,
    )
    assert (options.hlsearch, options.wrap, options.expandtab) == (True, False, False)
    assert (options.tabstop, options.shiftwidth) == (2, 3)
    options = edit(LINES, ":set number\r:set nonumber norelativenumber\r").options
    assert not options.number and not options.relativenumber
    assert "nonumber" in edit(LINES, ":set\r").message


def test_command_line_details(edit):
    assert text_after(edit, LINES, ":  %s/a/X/ \r") == "X1 a2 a3\nb1 X2\nc1\nd1 X4"
    assert text_after(edit, LINES, "::d\r") == "b1 a2\nc1\nd1 a4"
    assert text_after(edit, LINES, ":d" + ESC + "x") == "1 a2 a3\nb1 a2\nc1\nd1 a4"  # cancelled
    assert text_after(edit, LINES, ":\rx") == "1 a2 a3\nb1 a2\nc1\nd1 a4"
    assert text_after(edit, LINES, ':" a comment\rx') == "1 a2 a3\nb1 a2\nc1\nd1 a4"


# -- indentation ------------------------------------------------------------------------

CODE = "if x:\n    y\nz\n"


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (">>", "    if x:\n    y\nz"),
        ("2>>", "    if x:\n        y\nz"),
        ("j<<", "if x:\ny\nz"),
        ("j<<<<", "if x:\ny\nz"),
        (">j", "    if x:\n        y\nz"),
        ("Vjj>", "    if x:\n        y\n    z"),
        ("Vj2>", "        if x:\n            y\nz"),
        (">>.", "        if x:\n    y\nz"),
        (":set sw=2\r>>", "  if x:\n    y\nz"),
        (":set noet ts=4\r>>j>>", "\tif x:\n\t\ty\nz"),
        (":set noet ts=8 sw=4\rj>>", "if x:\n\ty\nz"),
        (":set noet ts=8 sw=4\rj>>>>", "if x:\n\t    y\nz"),
        (":set sw=0 ts=3\r>>", "   if x:\n    y\nz"),
    ],
)
def test_shifting_follows_shiftwidth_and_expandtab(edit, keys, expected):
    assert text_after(edit, CODE, keys) == expected


def test_shifting_leaves_blank_lines_alone(edit):
    assert text_after(edit, "a\n\nb\n", "Vjj>") == "    a\n\n    b"


def test_tab_key(edit):
    assert text_after(edit, "x\n", "i\t" + ESC) == "    x"
    assert text_after(edit, "x\n", "a\t" + ESC) == "x   "  # to the next multiple of shiftwidth
    assert text_after(edit, "x\n", ":set noet\ri\t" + ESC) == "\tx"
    assert text_after(edit, "x\n", ":set sw=2\ri\t" + ESC) == "  x"


def test_new_lines_keep_the_indentation(edit):
    assert text_after(edit, "    a\n", "A\rb" + ESC) == "    a\n    b"


def test_makefiles_use_real_tabs(edit):
    editor = edit("all:\n", "o\techo" + ESC, name="Makefile")
    assert editor.buffer.text == "all:\n\techo"
    assert not editor.options.expandtab


# -- startup file, status and messages -----------------------------------------------


def test_vimrc(edit, tmp_path):
    (tmp_path / ".wynter_vimrc").write_text('" my settings\nset nu\n\n:set ts=4 sw=2\n')
    options = edit("x\n", "").options
    assert (options.number, options.tabstop, options.shiftwidth) == (True, 4, 2)


def test_vimrc_errors_are_reported(edit, tmp_path):
    (tmp_path / ".wynter_vimrc").write_text("set nu\nset bogus\nset ts=2\n")
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        editor = Editor()
        pipe.send_text(QUIT)
        editor.run()
    assert editor.options.number
    assert editor.options.tabstop == 8
    assert editor.message.endswith(".wynter_vimrc line 2: E518: Unknown option: bogus")


def test_status_line(edit):
    def status(editor: Editor) -> tuple[str, str]:
        return editor._status_left(), editor._status_right()

    assert edit("one\ntwo\n", "jl", probe=status).probed == (" file.txt", "2,2   All ")
    assert edit("one\n", "x", probe=status).probed == (" file.txt [+]", "1,1   All ")
    long = "".join(f"{n}\n" for n in range(100))
    assert edit(long, "", probe=status).probed[1] == "1,1   Top "
    assert edit(long, "G", probe=status).probed[1] == "100,1   Bot "
    assert edit(long, "50G", probe=status).probed[1].split()[1].endswith("%")


def test_file_info_and_interrupt_hint(edit):
    assert edit("one\ntwo\n", "j\x07").message == '"file.txt" 2 lines --100%--'
    assert edit("one\ntwo\n", "x\x07").message == '"file.txt" [Modified] 2 lines --50%--'
    assert "abandon all changes" in edit("one\n", "\x03").message
    assert text_after(edit, "one\n", "ia\x03x") == "one"  # Ctrl+C leaves insert mode


def test_goto_line(edit):
    editor = edit("a\n  b\nc\n", "")
    editor.goto_line(1)
    assert cursor(editor) == (2, 3)
    editor.goto_line(10**9)
    assert cursor(editor) == (3, 1)


def test_tildes_mark_the_rows_past_the_end(edit):
    def free_rows(editor: Editor) -> int:
        info = editor.window.render_info
        return info.window_height - len(info.displayed_lines)

    # 12 screen rows, less the status and message lines, less the two lines of text.
    assert edit("one\ntwo\n", "", probe=free_rows).probed == 8
    assert edit("x\n" * 50, "", probe=free_rows).probed == 0


def test_syntax_highlighting_is_chosen_by_file_name(edit):
    from prompt_toolkit.lexers import PygmentsLexer, SimpleLexer

    assert isinstance(edit("x = 1\n", "", name="code.py").lexer, PygmentsLexer)
    assert isinstance(edit("x\n", "", name="notes.unknown-extension").lexer, SimpleLexer)


def test_vim_builtin_needs_a_terminal(run):
    assert run("vim file.txt").err == "vim: output is not a terminal\n"
    assert run("vi file.txt").status == 2
    assert not Path("file.txt").exists()


def test_edit_entry_point(shell, tmp_path):
    from wynter import vim
    from wynter.__main__ import main

    (tmp_path / "f.txt").write_bytes(b"one\ntwo\nthree\n")
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        pipe.send_text("ddZZ")
        vim.edit(["+2", "f.txt"])
    assert (tmp_path / "f.txt").read_bytes() == b"one\nthree\n"

    with create_pipe_input() as pipe, create_app_session(input=pipe, output=Screen()):
        pipe.send_text("ddZZ")
        assert main(["--vim", "+", "f.txt"]) == 0
    assert (tmp_path / "f.txt").read_bytes() == b"one\n"

    with pytest.raises(ValueError, match="only one file"):
        vim.edit(["a", "b"])
    with pytest.raises(ValueError, match="unsupported option '-R'"):
        vim.edit(["-R", "a"])
    assert main(["--vim", "a", "b"]) == 2
