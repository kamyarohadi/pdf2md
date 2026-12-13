# pdf2md

A small command-line tool that converts PDF files to Markdown, using
Microsoft's [markitdown](https://github.com/microsoft/markitdown) library.

- Convert one file, several files, or a whole folder (optionally recursive)
- Write `.md` files next to the PDFs, into a chosen output path, or to stdout
- Skips existing `.md` files unless you pass `--force`
- Keeps going when one file fails, and exits non-zero at the end
- Shows progress on large PDFs (page count, spinner or heartbeat, elapsed time)
- `--timeout` and `--json` for scripts and AI agents

## Installation

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/kamyarohadi/pdf2md
```

This puts a `pdf2md` command in `~/.local/bin` (run `uv tool update-shell`
if that folder isn't on your `PATH`).

> **Note:** markitdown depends on `onnxruntime`, which may not have wheels for
> the newest Python release yet. If installation fails with a wheel/ABI error,
> pick a supported Python explicitly:
>
> ```sh
> uv tool install --python 3.13 git+https://github.com/kamyarohadi/pdf2md
> ```

## Usage

```sh
pdf2md report.pdf                  # writes report.md next to report.pdf
pdf2md a.pdf b.pdf                 # converts several files
pdf2md docs/                       # every *.pdf directly inside docs/
pdf2md docs/ -r                    # ...and in all subfolders
pdf2md report.pdf -o notes.md      # single input: -o is the output file
pdf2md a.pdf b.pdf -o out/         # multiple inputs: -o is an output directory
pdf2md docs/ -r -o out/            # subfolder structure is kept under out/
pdf2md report.pdf --stdout | less  # print instead of writing a file
pdf2md docs/ -f                    # overwrite existing .md files
pdf2md docs/ -r --json --timeout 300   # machine-readable result, 5 min limit per file
```

| Option              | Description                                                     |
| ------------------- | --------------------------------------------------------------- |
| `-r`, `--recursive` | Search subfolders when a folder is given                        |
| `-o`, `--output`    | Output file (single input) or output directory (multiple inputs) |
| `--stdout`          | Print Markdown to stdout instead of writing files               |
| `-f`, `--force`     | Overwrite existing `.md` files (otherwise they are skipped)     |
| `-q`, `--quiet`     | Print only warnings and errors (no progress output)             |
| `--timeout SECONDS` | Give up on any single PDF that takes longer than this; it is reported as a timeout and the next file starts |
| `--max-chars N`     | Largest amount of text to extract from one PDF; accepts `k`/`M` suffixes (default `25M`, roughly 10,000 pages) |
| `--json`            | Print a JSON summary of every file to stdout when done (not with `--stdout`) |
| `--version`         | Show the version                                                |
| `-h`, `--help`      | Show help                                                       |

Errors and progress messages go to stderr, so stdout only ever holds
Markdown (`--stdout`) or JSON (`--json`).

### Size limit

markitdown refuses PDFs whose text exceeds a character limit, to protect
against hostile files that would use unbounded memory. Its built-in limit
is about one million characters (a 350–450 page book), so pdf2md raises it to
25 million characters by default. If a PDF still hits the limit, the error says
so and you can raise it, or lower it when converting untrusted files:

```sh
pdf2md huge.pdf --max-chars 100M
pdf2md untrusted.pdf --max-chars 2M
```

### Progress on large PDFs

Large PDFs can take minutes to convert. Before each file, pdf2md prints its
position, page count and size, and after it the time taken:

```text
[3/12] Converting report.pdf (312 pages, 48 MB)...
report.pdf -> report.md (2m 05s)
```

While a file is converting, a spinner with the elapsed time is shown when
stderr is a terminal. When it is not (pipes, CI logs, AI agents), a plain line
is printed every 15 seconds instead, so it is always clear the tool is still
working:

```text
pdf2md: still converting report.pdf (45s elapsed)
```

### Exit codes

| Code | Meaning                                                          |
| ---- | ---------------------------------------------------------------- |
| `0`  | Every file converted (or skipped because its `.md` already exists) |
| `1`  | At least one input failed (missing file, invalid PDF, write error) |
| `2`  | Invalid command-line usage                                       |
| `3`  | At least one file hit `--timeout` (takes precedence over `1`)    |
| `130`| Interrupted with Ctrl-C                                          |

### Use from scripts and AI agents

```sh
pdf2md docs/ -r --json --timeout 300
```

`--json` prints one object to stdout when the run finishes:

```json
{
  "files": [
    {
      "input": "docs/report.pdf",
      "status": "converted",
      "output": "docs/report.md",
      "pages": 312,
      "seconds": 125.4,
      "error": null
    }
  ],
  "summary": {"converted": 1, "skipped": 0, "failed": 0, "timeout": 0},
  "exit_code": 0
}
```

`status` is one of `converted`, `skipped`, `failed` or `timeout`; `error`
explains anything that was not converted. Use `--timeout` so a pathological
PDF cannot block a run indefinitely, and `pdf2md --help` for the full
reference.

### About the output

PDFs store positioned text, not document structure. The Markdown you get is
**mostly plain text with limited structure**: headings, tables, lists and
multi-column layouts are often not recovered, and scanned (image-only) PDFs
produce little or no text because no OCR is performed.

## Upgrade

```sh
uv tool upgrade pdf2md
# or reinstall the latest version from GitHub:
uv tool install --force git+https://github.com/kamyarohadi/pdf2md
```

## Uninstall

```sh
uv tool uninstall pdf2md
```

## Development

```sh
git clone https://github.com/kamyarohadi/pdf2md
cd pdf2md
uv sync
uv run pytest
uv run pdf2md --help
```

The tests generate small dummy PDFs at runtime, so no sample documents are
stored in the repository.

## License

[MIT](LICENSE)
