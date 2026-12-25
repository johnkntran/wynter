from __future__ import annotations

import threading
import time

import pytest

from wynter.builtins import Context
from wynter.builtins.text import grep, tail

POEM = "The quick brown fox\njumps over\nthe lazy dog\nFoxes are quick\n"


@pytest.fixture
def poem(tmp_path):
    (tmp_path / "poem.txt").write_text(POEM)
    (tmp_path / "other.txt").write_text("no match here\na fox appears\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.txt").write_text("deep fox\n")
    return tmp_path


def test_grep_basic(run, poem):
    assert run("grep quick poem.txt").out == "The quick brown fox\nFoxes are quick\n"
    assert run("grep quick", stdin=POEM.encode()).out == "The quick brown fox\nFoxes are quick\n"
    assert run("cat poem.txt | grep lazy").out == "the lazy dog\n"


def test_grep_status(run, poem):
    assert run("grep quick poem.txt").status == 0
    assert run("grep absent poem.txt").status == 1
    result = run("grep fox missing.txt")
    assert result.status == 2
    assert result.err.startswith("grep: missing.txt: ")
    assert run("grep").status == 2
    assert "invalid pattern" in run("grep '(' poem.txt").err


def test_grep_flags(run, poem):
    assert run("grep -i the poem.txt").out == "The quick brown fox\nthe lazy dog\n"
    assert run("grep -v quick poem.txt").out == "jumps over\nthe lazy dog\n"
    assert run("grep -n fox poem.txt").out == "1:The quick brown fox\n"
    assert run("grep -c quick poem.txt").out == "2\n"
    assert run("grep -in fox poem.txt").out == "1:The quick brown fox\n4:Foxes are quick\n"
    assert run("grep -iw fox poem.txt").out == "The quick brown fox\n"
    assert run("grep -q quick poem.txt") == (0, "", "")
    assert run("grep -q absent poem.txt").status == 1


def test_grep_patterns_are_regular_expressions(run, poem):
    assert run("grep -E '^the|over$' poem.txt").out == "jumps over\nthe lazy dog\n"
    assert run("grep 'qu.ck' poem.txt").out == "The quick brown fox\nFoxes are quick\n"
    assert run("grep -F 'qu.ck' poem.txt").status == 1


def test_grep_multiple_files(run, poem):
    assert run("grep fox poem.txt other.txt").out == (
        "poem.txt:The quick brown fox\nother.txt:a fox appears\n"
    )
    assert run("grep -l fox other.txt poem.txt").out == "other.txt\npoem.txt\n"
    assert run("grep -c fox poem.txt other.txt").out == "poem.txt:1\nother.txt:1\n"
    assert (
        run("grep -n fox *.txt").out
        == "other.txt:2:a fox appears\npoem.txt:1:The quick brown fox\n"
    )


def test_grep_recursive(run, poem):
    assert run("grep -r 'deep|appears'").out == "other.txt:a fox appears\nsub/deep.txt:deep fox\n"
    assert run("grep -rl fox .").out == "./other.txt\n./poem.txt\n./sub/deep.txt\n"
    assert run("grep -r deep sub").out == "sub/deep.txt:deep fox\n"


def test_grep_directory_without_recursive(run, poem):
    result = run("grep fox sub poem.txt")
    assert result.err == "grep: sub: Is a directory\n"
    assert result.out == "poem.txt:The quick brown fox\n"


def test_grep_binary_file(run, tmp_path):
    (tmp_path / "blob").write_bytes(b"\x00\x01needle\x00\n")
    assert run("grep needle blob").out == "Binary file blob matches\n"


def test_grep_handles_crlf_and_missing_final_newline(run, tmp_path):
    (tmp_path / "dos.txt").write_bytes(b"one\r\ntwo\r\nthree")
    assert run("grep 'e$' dos.txt").out == "one\nthree\n"


def test_grep_colors_matches_on_a_terminal(shell, tmp_path):
    class Terminal:
        def __init__(self):
            self.data = b""

        def isatty(self):
            return True

        def write(self, data):
            self.data += data

        def flush(self):
            pass

    (tmp_path / "f.txt").write_text("a fox\n")
    terminal = Terminal()
    grep(Context(shell, "grep", ["-n", "fox", "f.txt"], None, terminal, terminal))
    assert terminal.data.decode() == "\x1b[32m1\x1b[0m\x1b[36m:\x1b[0ma \x1b[1;31mfox\x1b[0m\n"


NUMBERS = "".join(f"{n}\n" for n in range(1, 21))


def test_head(run, tmp_path):
    (tmp_path / "n.txt").write_text(NUMBERS)
    assert run("head n.txt").out == NUMBERS[: NUMBERS.index("11")]
    assert run("head -n 3 n.txt").out == "1\n2\n3\n"
    assert run("head -3 n.txt").out == "1\n2\n3\n"
    assert run("head -n3", stdin=NUMBERS.encode()).out == "1\n2\n3\n"
    assert run("head -n 0 n.txt").out == ""
    assert run("head -n 100 n.txt").out == NUMBERS


def test_tail(run, tmp_path):
    (tmp_path / "n.txt").write_text(NUMBERS)
    assert run("tail n.txt").out == NUMBERS[NUMBERS.index("11") :]
    assert run("tail -n 2 n.txt").out == "19\n20\n"
    assert run("tail -2", stdin=NUMBERS.encode()).out == "19\n20\n"
    assert run("tail -n 0 n.txt").out == ""


def test_head_and_tail_with_several_files(run, tmp_path):
    (tmp_path / "a").write_text("1\n2\n")
    (tmp_path / "b").write_text("3\n4\n")
    assert run("head -n 1 a b").out == "==> a <==\n1\n\n==> b <==\n3\n"
    assert run("tail -n 1 a b").out == "==> a <==\n2\n\n==> b <==\n4\n"
    result = run("head -n 1 a nope")
    assert result.status == 1
    assert result.out == "==> a <==\n1\n"


def test_head_and_tail_errors(run):
    assert run("head -n x").err == "head: invalid number of lines: 'x'\n"
    assert run("tail -q").status == 2
    assert run("tail -f").err == "tail: -f needs exactly one file\n"


def test_tail_follow_prints_appended_data(shell, tmp_path):
    log = tmp_path / "log.txt"
    log.write_bytes(b"start\n")

    class Collector:
        def __init__(self):
            self.data = b""
            self.seen = threading.Event()

        def isatty(self):
            return False

        def write(self, data):
            self.data += data
            if b"appended" in self.data:
                self.seen.set()

        def flush(self):
            pass

    out = Collector()
    follower = threading.Thread(
        target=tail, args=(Context(shell, "tail", ["-f", str(log)], None, out, out),), daemon=True
    )
    follower.start()
    time.sleep(0.1)
    with log.open("ab") as file:
        file.write(b"appended\n")
    assert out.seen.wait(timeout=5)
    assert out.data == b"start\nappended\n"


def test_wc(run, tmp_path):
    (tmp_path / "poem.txt").write_bytes(POEM.encode())  # bytes: no CRLF translation on Windows
    (tmp_path / "one.txt").write_bytes(b"just one line")
    assert run("wc poem.txt").out == " 4 12 60 poem.txt\n"
    assert run("wc -l poem.txt").out == "4 poem.txt\n"
    assert run("wc -w", stdin=b"a b  c\n").out == "3\n"
    assert run("wc -c one.txt").out == "13 one.txt\n"
    assert run("wc -l one.txt").out == "0 one.txt\n"
    assert run("wc -lc poem.txt one.txt").out == " 4 60 poem.txt\n 0 13 one.txt\n 4 73 total\n"
    result = run("wc -l nope poem.txt")
    assert result.status == 1
    assert result.out == "4 poem.txt\n"
