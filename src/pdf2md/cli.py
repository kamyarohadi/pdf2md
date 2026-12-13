"""Command-line interface for pdf2md."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from pdf2md import __version__

PROG = "pdf2md"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_TIMEOUT = 3
EXIT_INTERRUPTED = 130

# How often a plain "still converting" line is printed when stderr is not a
# terminal, and how often the terminal spinner is redrawn.
HEARTBEAT_SECONDS = 15.0
SPINNER_INTERVAL = 0.1

# Default cap on the Markdown produced from one PDF, in characters. markitdown
# ships with a much lower cap (about 1M characters of text, i.e. a 350-450 page
# book); its limits guard against hostile PDFs that would use unbounded memory.
DEFAULT_MAX_CHARS = 25_000_000
# markitdown reads each page twice (pdfplumber and pdfminer) and counts every
# glyph it reads, so its glyph budget must be about twice the text we expect.
GLYPHS_PER_CHAR = 2

HELP_EPILOG = f"""\
progress:
  Before each file, pdf2md prints its position, page count and size, e.g.
    [3/12] Converting report.pdf (312 pages, 48 MB)...
  Large PDFs can take minutes. On a terminal, a spinner shows the elapsed time.
  When stderr is not a terminal (pipes, scripts, AI agents), pdf2md instead
  prints a plain line every {HEARTBEAT_SECONDS:g} seconds:
    pdf2md: still converting report.pdf (45s elapsed)
  Progress goes to stderr, so stdout holds only Markdown or JSON.

exit codes:
  {EXIT_OK}  every file converted (or skipped because its .md already exists)
  {EXIT_FAILED}  at least one file failed to convert or write
  {EXIT_USAGE}  invalid command-line usage
  {EXIT_TIMEOUT}  at least one file hit --timeout (takes precedence over {EXIT_FAILED})
  {EXIT_INTERRUPTED}  interrupted with Ctrl-C

for scripts and AI agents:
  pdf2md docs/ -r --json --timeout 300
  Use --json for a parseable result: one entry per file with "status"
  (converted | skipped | failed | timeout), "output", "pages",
  "seconds" and "error".

examples:
  pdf2md report.pdf                 writes report.md next to the PDF
  pdf2md a.pdf b.pdf -o out/        writes out/a.md and out/b.md
  pdf2md docs/ -r                   converts every PDF under docs/
  pdf2md report.pdf --stdout | less
"""


@dataclass(frozen=True)
class Job:
    """A single PDF to convert, plus the folder it was found in (if any)."""

    pdf: Path
    base_dir: Path | None = None


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number of seconds: '{value}'")
    if not seconds > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return seconds


def _char_count(value: str) -> int:
    """Parse a positive character count, allowing k/M suffixes (500k, 50M)."""
    text = value.strip().lower().replace("_", "")
    scale = 1
    if text.endswith("k"):
        scale, text = 1_000, text[:-1]
    elif text.endswith("m"):
        scale, text = 1_000_000, text[:-1]
    try:
        count = int(float(text) * scale)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"invalid character count: '{value}' (examples: 500000, 500k, 50M)"
        )
    if count <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return count


def _format_count(count: int) -> str:
    if count % 1_000_000 == 0:
        return f"{count // 1_000_000}M"
    if count % 1_000 == 0:
        return f"{count // 1_000}k"
    return str(count)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Convert PDF files to Markdown using Microsoft's markitdown.",
        epilog=HELP_EPILOG,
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
        "-q",
        "--quiet",
        action="store_true",
        help="print only warnings and errors (no progress, spinner or heartbeat)",
    )
    parser.add_argument(
        "--timeout",
        metavar="SECONDS",
        type=_positive_seconds,
        help=(
            "give up on any single PDF that takes longer than this "
            "(default: no limit); it is reported as a timeout and the next "
            "file starts"
        ),
    )
    parser.add_argument(
        "--max-chars",
        metavar="N",
        type=_char_count,
        default=DEFAULT_MAX_CHARS,
        help=(
            "largest amount of text to extract from one PDF, in characters; "
            "accepts k and M suffixes (default: "
            f"{_format_count(DEFAULT_MAX_CHARS)}, roughly 10,000 pages). "
            "Larger PDFs fail with a 'character limit exceeded' error"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a JSON summary of every file to stdout when done "
        "(cannot be combined with --stdout)",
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
) -> tuple[list[Job], list[tuple[str, str]], bool]:
    """Expand the input paths into PDF jobs.

    Returns (jobs, bad_inputs, any_input_was_a_folder), where bad_inputs is a
    list of (input, error message) pairs.
    """
    jobs: list[Job] = []
    seen: set[Path] = set()
    bad: list[tuple[str, str]] = []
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
            bad.append((raw, "does not exist"))

    return jobs, bad, saw_dir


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


def check_pdf_header(pdf: Path) -> None:
    # markitdown sniffs content and would silently fall back to its plain-text
    # converter for non-PDF data, so check the PDF signature ourselves.
    with pdf.open("rb") as fh:
        if b"%PDF-" not in fh.read(1024):
            raise NotAPdfError("not a valid PDF file (missing %PDF header)")


def count_pages(pdf: Path) -> int | None:
    """Read the page count from the PDF's page tree; None if it can't."""
    try:
        from pdfminer.pdfdocument import PDFDocument
        from pdfminer.pdfparser import PDFParser
        from pdfminer.pdftypes import resolve1

        with pdf.open("rb") as fh:
            doc = PDFDocument(PDFParser(fh))
            count = resolve1(resolve1(doc.catalog["Pages"])["Count"])
            return int(count)
    except Exception:
        return None


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}" if size < 10 else f"{size:.0f} {unit}"
        size /= 1024
    raise AssertionError("unreachable")


def format_duration(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f}s"
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes, secs = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m {secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m {secs:02d}s"


# --------------------------------------------------------------------------
# Conversion runs in a child process, so the main process stays free to show
# progress and can stop a conversion that exceeds --timeout.
# --------------------------------------------------------------------------


def _worker_main(conn) -> None:
    """Child process: convert the PDF paths it is sent, one at a time."""
    # Ctrl-C is handled by the parent, which stops this process itself.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Keep stray prints from libraries out of the parent's Markdown/JSON.
    sys.stdout = sys.stderr
    try:
        from markitdown import MarkItDown, PdfLimits

        converter = MarkItDown(enable_plugins=False)
    except Exception as exc:
        conn.send(("fatal", f"could not load markitdown: {exc}"))
        return
    conn.send(("ready", None))

    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        path, max_chars = request
        limits = PdfLimits(
            max_total_chars=max_chars * GLYPHS_PER_CHAR,
            max_output_chars=max_chars,
        )
        try:
            text = converter.convert(path, pdf_limits=limits).text_content
        except Exception as exc:  # markitdown raises a variety of errors
            conn.send(("error", str(exc) or type(exc).__name__))
        else:
            conn.send(("ok", text))


# The function the worker process runs; tests swap it for a slow stand-in.
WORKER_TARGET = _worker_main


class ConverterWorker:
    """A reusable converter process that is restarted after it is killed."""

    def __init__(self) -> None:
        self._proc: Any = None
        self._conn: Any = None

    def start(self) -> None:
        if self._proc is not None:
            return
        ctx = multiprocessing.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe()
        proc = ctx.Process(target=WORKER_TARGET, args=(child_conn,), daemon=True)
        proc.start()
        child_conn.close()
        self._proc, self._conn = proc, parent_conn
        try:
            kind, payload = parent_conn.recv()
        except (EOFError, OSError):
            self.kill()
            raise RuntimeError("the converter process failed to start")
        if kind != "ready":
            self.kill()
            raise RuntimeError(payload)

    def submit(self, pdf: Path, max_chars: int) -> None:
        self.start()
        self._conn.send((str(pdf), max_chars))

    def poll(self, timeout: float) -> tuple[str, str] | None:
        """Wait up to `timeout` seconds for a result: (kind, text) or None."""
        if not self._conn.poll(timeout):
            return None
        try:
            return self._conn.recv()
        except (EOFError, OSError):
            code = self._proc.exitcode if self._proc is not None else None
            self.kill()
            return (
                "error",
                f"the converter process exited unexpectedly (exit code {code})",
            )

    def kill(self) -> None:
        if self._proc is not None:
            if self._proc.is_alive():
                self._proc.terminate()
            self._proc.join(5)
            if self._proc.is_alive():  # pragma: no cover
                self._proc.kill()
                self._proc.join()
        if self._conn is not None:
            self._conn.close()
        self._proc = self._conn = None

    def close(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            try:
                self._conn.send(None)
            except OSError:
                pass
            self._proc.join(5)
        self.kill()


class Progress:
    """Progress messages on stderr: a spinner on a terminal, else heartbeats."""

    SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    ASCII_FRAMES = "|/-\\"

    def __init__(self, quiet: bool) -> None:
        self.quiet = quiet
        stream = sys.stderr
        self.tty = bool(getattr(stream, "isatty", lambda: False)())
        encoding = (getattr(stream, "encoding", None) or "").lower()
        self.frames = (
            self.SPINNER_FRAMES if encoding.startswith("utf") else self.ASCII_FRAMES
        )
        self._frame = 0
        self._shown = 0  # length of the spinner line currently on screen
        self._last_beat = 0.0

    def _write(self, text: str) -> None:
        sys.stderr.write(text)
        sys.stderr.flush()

    def start(self, index: int, total: int, pdf: Path, pages: int | None,
              size: int) -> None:
        self._last_beat = 0.0
        if self.quiet:
            return
        prefix = f"[{index}/{total}] " if total > 1 else ""
        details = [format_size(size)]
        if pages is not None:
            details.insert(0, f"{pages} page" + ("" if pages == 1 else "s"))
        self._write(f"{prefix}Converting {pdf} ({', '.join(details)})...\n")

    def tick(self, pdf: Path, elapsed: float) -> None:
        if self.quiet:
            return
        if self.tty:
            frame = self.frames[self._frame % len(self.frames)]
            self._frame += 1
            line = f"{frame} converting {pdf.name} ({format_duration(elapsed)})"
            pad = " " * max(0, self._shown - len(line))
            self._write(f"\r{line}{pad}")
            self._shown = len(line)
        elif elapsed - self._last_beat >= HEARTBEAT_SECONDS:
            self._last_beat = elapsed
            self._write(
                f"{PROG}: still converting {pdf} "
                f"({format_duration(elapsed)} elapsed)\n"
            )

    def clear(self) -> None:
        if self._shown:
            self._write("\r" + " " * self._shown + "\r")
            self._shown = 0

    def info(self, msg: str) -> None:
        if not self.quiet:
            self._write(msg + "\n")


def _run_one(worker: ConverterWorker, progress: Progress, pdf: Path,
             timeout: float | None, max_chars: int) -> tuple[str, str, float]:
    """Convert one PDF. Returns (status, markdown-or-error, seconds)."""
    worker.start()  # start-up time does not count towards --timeout
    start = time.monotonic()
    worker.submit(pdf, max_chars)
    try:
        while True:
            elapsed = time.monotonic() - start
            if timeout is not None and elapsed >= timeout:
                worker.kill()
                return (
                    "timeout",
                    f"timed out after {format_duration(timeout)}",
                    elapsed,
                )
            wait = SPINNER_INTERVAL
            if timeout is not None:
                wait = min(wait, timeout - elapsed)
            result = worker.poll(wait)
            if result is not None:
                kind, payload = result
                status = "converted" if kind == "ok" else "failed"
                return status, payload, time.monotonic() - start
            progress.tick(pdf, time.monotonic() - start)
    finally:
        progress.clear()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.json and args.stdout:
        parser.error("argument --json: not allowed with argument --stdout")

    progress = Progress(args.quiet)
    records: list[dict[str, Any]] = []

    def record(input_path: str, status: str, output: Path | None = None,
               pages: int | None = None, seconds: float | None = None,
               error: str | None = None) -> None:
        records.append({
            "input": input_path,
            "status": status,
            "output": str(output) if output is not None else None,
            "pages": pages,
            "seconds": round(seconds, 2) if seconds is not None else None,
            "error": error,
        })

    def finish(code: int) -> int:
        if args.json:
            counts = {
                s: sum(1 for r in records if r["status"] == s)
                for s in ("converted", "skipped", "failed", "timeout")
            }
            json.dump(
                {"files": records, "summary": counts, "exit_code": code},
                sys.stdout,
                indent=2,
                ensure_ascii=False,
            )
            sys.stdout.write("\n")
        return code

    jobs, bad_inputs, saw_dir = collect_jobs(args.inputs, args.recursive)
    for raw, message in bad_inputs:
        record(raw, "failed", error=message)
    if not jobs:
        if not bad_inputs:
            _err("no PDF files to convert")
        return finish(EXIT_FAILED)

    output: Path | None = args.output
    output_is_dir = output is not None and (
        len(jobs) > 1 or saw_dir or output.is_dir()
    )
    if output_is_dir and output.exists() and not output.is_dir():
        _err(f"output '{output}' is a file, but multiple inputs need a directory")
        return finish(EXIT_FAILED)

    failures = len(bad_inputs)
    converted = skipped = timeouts = 0
    first_stdout = True
    worker = ConverterWorker()
    try:
        for index, job in enumerate(jobs, start=1):
            source = str(job.pdf)
            dest = None
            if not args.stdout:
                dest = output_path_for(job, output, output_is_dir)
                if dest.exists() and not args.force:
                    _warn(f"'{dest}' already exists, skipping (use -f to overwrite)")
                    record(source, "skipped", output=dest,
                           error="output already exists")
                    skipped += 1
                    continue

            try:
                check_pdf_header(job.pdf)
                size = job.pdf.stat().st_size
            except (NotAPdfError, OSError) as exc:
                _err(f"failed to convert '{job.pdf}': {exc}")
                record(source, "failed", error=str(exc))
                failures += 1
                continue

            pages = count_pages(job.pdf)
            progress.start(index, len(jobs), job.pdf, pages, size)
            try:
                status, payload, seconds = _run_one(
                    worker, progress, job.pdf, args.timeout, args.max_chars
                )
            except RuntimeError as exc:  # the converter could not start
                _err(str(exc))
                record(source, "failed", pages=pages, error=str(exc))
                failures += 1
                break

            if status == "timeout":
                _err(f"'{job.pdf}' {payload}, skipping it")
                record(source, "timeout", pages=pages, seconds=seconds,
                       error=payload)
                timeouts += 1
                continue
            if status == "failed":
                if ("total character limit" in payload
                        or "output character limit" in payload):
                    payload += (
                        f" (limit: {_format_count(args.max_chars)} characters;"
                        " raise it with --max-chars)"
                    )
                _err(f"failed to convert '{job.pdf}': {payload}")
                record(source, "failed", pages=pages, seconds=seconds,
                       error=payload)
                failures += 1
                continue

            markdown = payload
            if args.stdout:
                if not first_stdout:
                    sys.stdout.write("\n")
                first_stdout = False
                sys.stdout.write(markdown)
                if not markdown.endswith("\n"):
                    sys.stdout.write("\n")
                sys.stdout.flush()
                progress.info(f"{job.pdf} converted ({format_duration(seconds)})")
            else:
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(markdown, encoding="utf-8")
                except OSError as exc:
                    _err(f"could not write '{dest}': {exc}")
                    record(source, "failed", pages=pages, seconds=seconds,
                           error=f"could not write '{dest}': {exc}")
                    failures += 1
                    continue
                progress.info(f"{job.pdf} -> {dest} ({format_duration(seconds)})")
            record(source, "converted", output=dest, pages=pages, seconds=seconds)
            converted += 1
    except KeyboardInterrupt:
        worker.kill()  # don't wait for a conversion that is still running
        progress.clear()
        _err("interrupted")
        return EXIT_INTERRUPTED
    finally:
        worker.close()

    if len(jobs) > 1 or failures or skipped or timeouts:
        parts = [f"{converted} converted", f"{skipped} skipped",
                 f"{failures} failed"]
        if timeouts:
            parts.append(f"{timeouts} timed out")
        progress.info(f"{PROG}: {', '.join(parts)}")

    if timeouts:
        return finish(EXIT_TIMEOUT)
    return finish(EXIT_FAILED if failures else EXIT_OK)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
