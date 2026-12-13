"""Command-line interface for pdf2md."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from pdf2md import __version__

PROG = "pdf2md"


@dataclass(frozen=True)
class Job:
    """A single PDF to convert, plus the folder it was found in (if any)."""

    pdf: Path
    base_dir: Path | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Convert PDF files to Markdown using Microsoft's markitdown.",
        epilog=(
            "examples:\n"
            "  pdf2md report.pdf                 writes report.md next to the PDF\n"
            "  pdf2md a.pdf b.pdf -o out/        writes out/a.md and out/b.md\n"
            "  pdf2md docs/ -r                   converts every PDF under docs/\n"
            "  pdf2md report.pdf --stdout | less"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        metavar="PATH",
        help="PDF file(s) or folder(s) containing PDFs",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="also search subfolders when a folder is given",
    )
    out = parser.add_mutually_exclusive_group()
    out.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        type=Path,
        help="output file (single input) or output directory (multiple inputs)",
    )
    out.add_argument(
        "--stdout",
        action="store_true",
        help="print the Markdown to stdout instead of writing files",
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="overwrite existing .md files (default: skip them)",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def _err(msg: str) -> None:
    print(f"{PROG}: error: {msg}", file=sys.stderr)


def _warn(msg: str) -> None:
    print(f"{PROG}: warning: {msg}", file=sys.stderr)


def _is_pdf(path: Path) -> bool:
    return path.suffix.lower() == ".pdf"


def collect_jobs(
    inputs: Sequence[str], recursive: bool
) -> tuple[list[Job], int, bool]:
    """Expand the input paths into PDF jobs.

    Returns (jobs, number_of_bad_inputs, any_input_was_a_folder).
    """
    jobs: list[Job] = []
    seen: set[Path] = set()
    failures = 0
    saw_dir = False

    def add(job: Job) -> None:
        key = job.pdf.resolve()
        if key not in seen:
            seen.add(key)
            jobs.append(job)

    for raw in inputs:
        path = Path(raw)
        if path.is_dir():
            saw_dir = True
            candidates = path.rglob("*") if recursive else path.iterdir()
            pdfs = sorted(p for p in candidates if p.is_file() and _is_pdf(p))
            if not pdfs:
                _warn(f"no PDF files found in '{path}'")
            for pdf in pdfs:
                add(Job(pdf, base_dir=path))
        elif path.is_file():
            if not _is_pdf(path):
                _warn(f"'{path}' does not have a .pdf extension; trying anyway")
            add(Job(path))
        else:
            _err(f"'{path}' does not exist")
            failures += 1

    return jobs, failures, saw_dir


def output_path_for(job: Job, output: Path | None, output_is_dir: bool) -> Path:
    if output is None:
        return job.pdf.with_suffix(".md")
    if not output_is_dir:
        return output
    if job.base_dir is not None:
        # Keep the folder structure so files from subfolders don't collide.
        rel = job.pdf.relative_to(job.base_dir).with_suffix(".md")
        return output / rel
    return output / job.pdf.with_suffix(".md").name


class NotAPdfError(ValueError):
    pass


def convert_pdf(converter, pdf: Path) -> str:
    # markitdown sniffs content and would silently fall back to its plain-text
    # converter for non-PDF data, so check the PDF signature ourselves.
    with pdf.open("rb") as fh:
        if b"%PDF-" not in fh.read(1024):
            raise NotAPdfError("not a valid PDF file (missing %PDF header)")
    result = converter.convert(str(pdf))
    return result.text_content


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    jobs, failures, saw_dir = collect_jobs(args.inputs, args.recursive)
    if not jobs:
        if failures == 0:
            _err("no PDF files to convert")
        return 1

    output: Path | None = args.output
    output_is_dir = output is not None and (
        len(jobs) > 1 or saw_dir or output.is_dir()
    )
    if output_is_dir and output.exists() and not output.is_dir():
        _err(f"output '{output}' is a file, but multiple inputs need a directory")
        return 1

    # Imported lazily so --help and --version stay fast.
    from markitdown import MarkItDown

    converter = MarkItDown(enable_plugins=False)

    converted = skipped = 0
    first_stdout = True
    for job in jobs:
        dest = None
        if not args.stdout:
            dest = output_path_for(job, output, output_is_dir)
            if dest.exists() and not args.force:
                _warn(f"'{dest}' already exists, skipping (use -f to overwrite)")
                skipped += 1
                continue

        try:
            markdown = convert_pdf(converter, job.pdf)
        except Exception as exc:  # markitdown raises a variety of errors
            _err(f"failed to convert '{job.pdf}': {exc}")
            failures += 1
            continue

        if args.stdout:
            if not first_stdout:
                sys.stdout.write("\n")
            first_stdout = False
            sys.stdout.write(markdown)
            if not markdown.endswith("\n"):
                sys.stdout.write("\n")
        else:
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(markdown, encoding="utf-8")
            except OSError as exc:
                _err(f"could not write '{dest}': {exc}")
                failures += 1
                continue
            print(f"{job.pdf} -> {dest}", file=sys.stderr)
        converted += 1

    if len(jobs) > 1 or failures or skipped:
        print(
            f"{PROG}: {converted} converted, {skipped} skipped, {failures} failed",
            file=sys.stderr,
        )
    return 1 if failures else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
