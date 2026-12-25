# Wynter

A lightweight, Bash-flavored shell for Windows, written in Python.

Wynter is a personal replacement for Command Prompt and PowerShell that brings
the everyday ergonomics of Bash on Linux and macOS: forward-slash paths, `ls`,
`&&`, pipes, `~`, and so on. It runs inside Windows Terminal (or any other
terminal) and is meant for interactive use, not for running `.sh` scripts.

```
~/code/wynter (main) $ ls -la | grep toml && echo "found in $PWD"
-rw-rw-rw-  612 Dec 24 09:12 pyproject.toml
found in C:/Users/me/code/wynter
```

## Install

Wynter needs Python 3.12 or newer.

```
uv tool install git+https://github.com/johnkntran/wynter
```

Then run `wynter`. To make it a Windows Terminal profile, add this to the
`profiles.list` array in Windows Terminal's `settings.json`:

```json
{ "name": "Wynter", "commandline": "wynter", "startingDirectory": "%USERPROFILE%" }
```

`wynter -c "COMMAND"` runs a single command line and exits.

## Features

- **Bash-like command language**: pipes, redirections, `&&` / `||` / `;`,
  quoting, variables, command substitution, globbing, tilde expansion, aliases.
- **Built-in Unix commands** that work the same everywhere, with no external
  tools to install.
- **Syntax highlighting as you type**: a command name turns green when it
  resolves to something runnable and red when it does not.
- **Autosuggestions** from history, shown dimmed after the cursor; press
  <kbd>→</kbd> or <kbd>Ctrl</kbd>+<kbd>E</kbd> to accept.
- **Tab completion** for commands and paths, Readline style: the first
  <kbd>Tab</kbd> completes as far as it can, the second lists the candidates.
- **Persistent history** with <kbd>Ctrl</kbd>+<kbd>R</kbd> search; <kbd>↑</kbd>
  recalls earlier commands starting with what you have typed.
- **A prompt** showing the working directory, the git branch, and a `$` that
  turns red after a failed command.

## The command language

| Syntax | Meaning |
|---|---|
| `a \| b` | Pipe the output of `a` into `b` |
| `a && b`, `a \|\| b`, `a; b` | Run `b` if `a` succeeds / if `a` fails / regardless |
| `> file`, `>> file`, `< file` | Redirect output (truncate / append) and input |
| `2> file`, `2>&1`, `>&2`, `&> file` | Redirect or merge standard error |
| `'literal'`, `"with $expansion"`, `\x` | Quoting, as in Bash |
| `$NAME`, `${NAME}`, `$?` | Variables and the last exit status |
| `$(command)`, `` `command` `` | Command substitution |
| `*`, `?`, `[abc]` | Globbing; a pattern that matches nothing is left as typed |
| `~`, `~/path` | Home directory |
| `NAME=value`, `NAME=value command` | Set a shell variable / set it for one command |
| `# comment` | Comment |

A line that ends inside a quote or after `|`, `&&`, `||` or `\` continues on
the next line.

`/dev/null` works as a redirection target (`command > /dev/null 2>&1`).

### Builtin commands

| Kind | Commands |
|---|---|
| Shell | `cd`, `pwd`, `echo`, `export`, `unset`, `alias`, `unalias`, `source`, `history`, `which`, `command`, `clear`, `exit` |
| Files | `ls`, `cat`, `cp`, `mv`, `rm`, `mkdir`, `touch` |
| Text | `grep`, `head`, `tail`, `wc`, `less` |

Each supports the common short options, for example `ls -la`, `rm -rf`,
`cp -r`, `mkdir -p`, `grep -rin`, `head -n 5` and `tail -f`. Anything else on
`PATH` runs as an external program, including `.exe`, `.bat` and `.cmd` files.
A builtin always wins over a program of the same name; use `command NAME` to
run the program instead.

### `less`

`less FILE` or `COMMAND | less` pages through text full-screen, showing ANSI
colors. Press `h` inside it for a reminder of the keys.

| Keys | Action |
|---|---|
| `j` / `k`, <kbd>↓</kbd> / <kbd>↑</kbd>, <kbd>Enter</kbd> | Scroll one line |
| <kbd>Space</kbd> / `b`, <kbd>PgDn</kbd> / <kbd>PgUp</kbd> | Scroll one page |
| `d` / `u` | Scroll half a page |
| `g` / `G` | Jump to the top / bottom |
| `/pattern`, `?pattern` | Search forward / backward (Python regular expression) |
| `n` / `N` | Next / previous match |
| `q` | Quit |

### Differences from Bash

Wynter is deliberately a subset. Things to know:

- **Paths** are written `C:/Users/me/file.txt`. Backslash is the escape
  character, as in Bash, so quote a pasted Windows path: `'C:\Users\me'`.
- **`PATH` entries** are separated by `;`, the Windows convention.
- **`grep` patterns** are Python regular expressions, which are close to
  `grep -E`. Use `-F` for fixed strings.
- **Programs in the current directory** are not run by bare name. Type
  `./tool`, as in Bash (and unlike Command Prompt).
- **GUI programs** such as Notepad start without blocking the prompt, as they
  do in Command Prompt. Console programs run in the foreground.
- **`$HOME`** is available inside Wynter but is not exported to programs it
  starts, so their behavior does not change.
- **Not supported**: background jobs (`&`, `fg`, `bg`), control flow (`if`,
  `for`, `while`), functions, subshells, here-documents, brace expansion
  (`{a,b}`), and arithmetic (`$((...))`).

## Configuration

| File | Purpose |
|---|---|
| `~/.wynterrc` | Commands run at startup, typically `alias` and `export` lines |
| `~/.wynter_history` | Command history |

```sh
# ~/.wynterrc
alias ll='ls -la'
alias gs='git status'
export PYTHONUTF8=1
```

## Development

The code is platform-neutral Python, so the test suite runs on Linux and macOS
as well as Windows. A dev container is provided; in it, or on any machine with
[uv](https://docs.astral.sh/uv/):

```
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
uv run wynter
```

### Layout

| Module | Role |
|---|---|
| `lexer.py`, `parser.py` | Tokenize and parse a command line into a small AST |
| `expand.py` | Tilde, variable and command substitution; word splitting; globbing |
| `executor.py` | Run pipelines: redirections, builtins, external programs |
| `shell.py` | Shell state: variables, aliases, exit status |
| `builtins/` | The builtin commands |
| `pager.py` | The `less` pager |
| `console.py` | Windows console specifics |
| `repl.py`, `prompt.py`, `highlight.py`, `completion.py` | The interactive layer, built on [prompt_toolkit](https://python-prompt-toolkit.readthedocs.io/) |
