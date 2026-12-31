# Wynter

example edit. A lightweight, Bash-flavored shell for Windows, written in Python.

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

Download `wynter-windows-x64.zip` from the
[latest release](https://github.com/johnkntran/wynter/releases/latest), unzip
it anywhere, and run `wynter.exe` from the `wynter` folder. It needs nothing
else installed. The program is not code-signed, so Windows SmartScreen may ask
for confirmation the first time.

To make it a Windows Terminal profile, add this to the `profiles.list` array
in Windows Terminal's `settings.json`, with the path to where you unzipped it:

```json
{ "name": "Wynter", "commandline": "C:/Tools/wynter/wynter.exe", "startingDirectory": "%USERPROFILE%" }
```

Alternatively, with Python 3.12 or newer and [uv](https://docs.astral.sh/uv/),
install from source and use `"commandline": "wynter"`:

```
uv tool install git+https://github.com/johnkntran/wynter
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
- **A built-in `vim`**: a modal editor implementing a faithful subset of Vim,
  with syntax highlighting. See [below](#vim).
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
| Text | `grep`, `head`, `tail`, `wc`, `less`, `vim` |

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

## `vim`

`vim FILE` (or `vi`) opens the built-in editor; `vim +42 FILE` opens it at a
line. It is a subset of Vim, not Vim itself: it does not read your `.vimrc` or
run plugins. What it does implement behaves like Vim.

| Area | Supported |
|---|---|
| Modes | Normal, insert, replace (`R`), visual (`v`, `V`, <kbd>Ctrl</kbd>+<kbd>V</kbd>) |
| Motions | `h j k l`, `w b e ge W B E`, `0 ^ $`, `gg G`, `f F t T ; ,`, `%`, `{ }`, `H M L`, `+ -`, <kbd>Ctrl</kbd>+<kbd>D</kbd>/<kbd>U</kbd>/<kbd>F</kbd>/<kbd>B</kbd>, all with counts |
| Operators | `d c y > < gu gU g~ gq`, with any motion or text object, doubled (`dd`, `yy`, `>>`, `gqq`), or on a visual selection |
| Text objects | `iw aw iW aW`, `ip ap`, `i" a"` (and `'`, `` ` ``), `i( a(` (and `[ { <`, `ib`, `iB`) |
| Editing | `i a I A o O`, `x X r s S C D J p P ~`, `u`, <kbd>Ctrl</kbd>+<kbd>R</kbd>, `.` |
| Registers and macros | `"a` to `"z`, `"_`; `qa` … `q`, `@a` |
| Search | `/` `?` `n` `N` `*` `#`, with Vim's pattern syntax |
| Commands | `:w` `:q` `:wq` `:x` `:e` `:s` `:d` `:set` `:noh`, `:N`, `ZZ`, `ZQ`; ranges such as `%`, `5,10`, `.,$`, `'<,'>` |

An undo step is one whole command, including everything typed in one visit to
insert mode, and `.` repeats the last change.

Search patterns use Vim's syntax: `\(a\|b\)\+` groups, alternates and repeats;
`\<word\>` matches a whole word; `\c` ignores case; and a leading `\v` switches
to "very magic" syntax, where `(a|b)+` needs no backslashes. In `:s`, the
replacement understands `&`, `\1` to `\9`, `\r` and `\t`, and the flags `g`
and `i`.

Files are read and written as UTF-8. Windows (CRLF) line endings are detected
and kept; new files get Unix (LF) endings unless you `:set ff=dos`.

### Options

Set these with `:set`, or put the same lines in `~/.wynter_vimrc` to make them
permanent.

| Option | Default | Meaning |
|---|---|---|
| `number`, `nu` | off | Show line numbers |
| `relativenumber`, `rnu` | off | Number lines relative to the cursor |
| `hlsearch`, `hls` | off | Highlight all search matches (`:noh` hides them) |
| `ignorecase`, `ic` | off | Search ignoring case |
| `smartcase`, `scs` | off | ... unless the pattern has an upper-case letter |
| `wrap` | on | Wrap long lines |
| `expandtab`, `et` | on | <kbd>Tab</kbd> inserts spaces |
| `shiftwidth`, `sw` | 4 | Width of an indent step (`>>`, `<<`, <kbd>Tab</kbd>) |
| `tabstop`, `ts` | 8 | Displayed width of a tab character |
| `fileformat`, `ff` | from file | `unix` or `dos` line endings |

Makefiles and Go files are indented with real tabs regardless.

```vim
" ~/.wynter_vimrc
set number hlsearch
set ignorecase smartcase
```

### Not supported

Multiple buffers, windows and tabs; marks and the jump list; folding; key
mappings, Vimscript and plugins; the system clipboard registers (`"+`, `"*`);
`:g`, `:!` and `:r`; incremental search; completion; and sentence and tag text
objects.

### Using it from other programs

Programs that start an editor themselves cannot see a shell builtin, so Wynter
also exposes the editor as a command:

```
git config --global core.editor "wynter --vim"
```

## Configuration

| File | Purpose |
|---|---|
| `~/.wynterrc` | Commands run at startup, typically `alias` and `export` lines |
| `~/.wynter_history` | Command history |
| `~/.wynter_vimrc` | Editor options, one `:` command per line |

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

CI runs the same checks on Windows and Linux.

### Releasing

Releases are cut from `main`.

1. Set the new version in `src/wynter/__init__.py`, the one place it is
   written, and get that merged into `main`.
2. Tag that commit on `main` with the same version and push the tag:

   ```
   git switch main && git pull
   git tag v0.2.0
   git push origin v0.2.0
   ```

The Release workflow then runs the tests on Windows, builds the standalone
bundle with PyInstaller, smoke-tests it in a Windows pseudo-console (a
command, an edit in `vim`, a file in `less`), and publishes
`wynter-windows-x64.zip` as a GitHub release. It refuses a tag that does not
match the version.

The same workflow builds and smoke-tests the bundle for every pull request,
without publishing. The zip is attached to the workflow run, which is a way to
try a change on Windows without installing Python.

To build the bundle locally, for whichever platform you are on:

```
uv run --group release python scripts/bundle.py
uv run --group release python scripts/smoke_test.py dist/wynter/wynter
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
| `vim/` | The editor: `editor.py` (buffer, file, screen), `bindings.py` (keys), `commands.py` (`:` commands), `search.py` |
| `console.py` | Windows console specifics |
| `scripts/` | Building and smoke-testing the standalone bundle |
| `repl.py`, `prompt.py`, `highlight.py`, `completion.py` | The interactive layer, built on [prompt_toolkit](https://python-prompt-toolkit.readthedocs.io/) |
