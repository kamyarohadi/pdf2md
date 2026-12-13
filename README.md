# pdf2md

A small command-line tool that converts PDF files to Markdown, using
Microsoft's [markitdown](https://github.com/microsoft/markitdown) library.

- Convert one file, several files, or a whole folder (optionally recursive)
- Write `.md` files next to the PDFs, into a chosen output path, or to stdout
- Skips existing `.md` files unless you pass `--force`
- Keeps going when one file fails, and exits non-zero at the end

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
```

| Option              | Description                                                     |
| ------------------- | --------------------------------------------------------------- |
| `-r`, `--recursive` | Search subfolders when a folder is given                        |
| `-o`, `--output`    | Output file (single input) or output directory (multiple inputs) |
| `--stdout`          | Print Markdown to stdout instead of writing files               |
| `-f`, `--force`     | Overwrite existing `.md` files (otherwise they are skipped)     |
| `--version`         | Show the version                                                |
| `-h`, `--help`      | Show help                                                       |

Errors and progress messages go to stderr. The exit code is `1` if any
input failed (missing file, invalid PDF, write error), and `0` otherwise.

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
