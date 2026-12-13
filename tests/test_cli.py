from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

import pytest

from pdf2md import __version__, cli
from pdf2md.cli import main


def test_single_file_writes_md_next_to_pdf(pdf_factory):
    pdf = pdf_factory("sample.pdf", "Quarterly widget report", "All dummy text")
    assert main([str(pdf)]) == 0
    md = pdf.with_suffix(".md")
    assert md.exists()
    text = md.read_text(encoding="utf-8")
    assert "Quarterly widget report" in text
    assert "All dummy text" in text


def test_multiple_files(pdf_factory):
    a = pdf_factory("a.pdf", "Alpha text")
    b = pdf_factory("b.pdf", "Bravo text")
    assert main([str(a), str(b)]) == 0
    assert "Alpha text" in a.with_suffix(".md").read_text()
    assert "Bravo text" in b.with_suffix(".md").read_text()


def test_folder_non_recursive(tmp_path, pdf_factory):
    pdf_factory("docs/one.pdf", "One")
    pdf_factory("docs/sub/two.pdf", "Two")
    (tmp_path / "docs" / "notes.txt").write_text("not a pdf")
    assert main([str(tmp_path / "docs")]) == 0
    assert (tmp_path / "docs" / "one.md").exists()
    assert not (tmp_path / "docs" / "sub" / "two.md").exists()
    assert not (tmp_path / "docs" / "notes.md").exists()


def test_folder_recursive(tmp_path, pdf_factory):
    pdf_factory("docs/one.pdf", "One")
    pdf_factory("docs/sub/two.pdf", "Two")
    assert main([str(tmp_path / "docs"), "-r"]) == 0
    assert (tmp_path / "docs" / "one.md").exists()
    assert (tmp_path / "docs" / "sub" / "two.md").exists()


def test_output_file_for_single_input(tmp_path, pdf_factory):
    pdf = pdf_factory("in.pdf", "Custom output")
    out = tmp_path / "elsewhere" / "result.md"
    assert main([str(pdf), "-o", str(out)]) == 0
    assert "Custom output" in out.read_text()
    assert not pdf.with_suffix(".md").exists()


def test_output_dir_for_multiple_inputs(tmp_path, pdf_factory):
    a = pdf_factory("a.pdf", "Alpha")
    b = pdf_factory("b.pdf", "Bravo")
    out = tmp_path / "out"
    assert main([str(a), str(b), "-o", str(out)]) == 0
    assert (out / "a.md").exists()
    assert (out / "b.md").exists()


def test_output_dir_keeps_subfolders(tmp_path, pdf_factory):
    pdf_factory("docs/x.pdf", "Top")
    pdf_factory("docs/sub/x.pdf", "Nested")
    out = tmp_path / "out"
    assert main([str(tmp_path / "docs"), "-r", "-o", str(out)]) == 0
    assert "Top" in (out / "x.md").read_text()
    assert "Nested" in (out / "sub" / "x.md").read_text()


def test_stdout(pdf_factory, capsys):
    pdf = pdf_factory("s.pdf", "Printed to stdout")
    assert main([str(pdf), "--stdout"]) == 0
    captured = capsys.readouterr()
    assert "Printed to stdout" in captured.out
    assert not pdf.with_suffix(".md").exists()


def test_existing_md_skipped_without_force(pdf_factory, capsys):
    pdf = pdf_factory("keep.pdf", "New content")
    md = pdf.with_suffix(".md")
    md.write_text("old content")
    assert main([str(pdf)]) == 0
    assert md.read_text() == "old content"
    assert "already exists" in capsys.readouterr().err


def test_force_overwrites(pdf_factory):
    pdf = pdf_factory("over.pdf", "New content")
    md = pdf.with_suffix(".md")
    md.write_text("old content")
    assert main([str(pdf), "--force"]) == 0
    assert "New content" in md.read_text()


def test_missing_file_fails_but_converts_the_rest(tmp_path, pdf_factory, capsys):
    good = pdf_factory("good.pdf", "Still converted")
    missing = tmp_path / "missing.pdf"
    assert main([str(missing), str(good)]) == 1
    assert good.with_suffix(".md").exists()
    assert "does not exist" in capsys.readouterr().err


def test_corrupt_pdf_fails_but_converts_the_rest(tmp_path, pdf_factory, capsys):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not really a pdf")
    good = pdf_factory("good.pdf", "Still converted")
    assert main([str(bad), str(good)]) == 1
    assert good.with_suffix(".md").exists()
    assert "failed to convert" in capsys.readouterr().err


def test_empty_folder(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert main([str(tmp_path / "empty")]) == 1
    assert "no PDF files" in capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_stdout_and_output_are_exclusive(pdf_factory, tmp_path):
    pdf = pdf_factory("x.pdf")
    with pytest.raises(SystemExit) as exc:
        main([str(pdf), "--stdout", "-o", str(tmp_path / "x.md")])
    assert exc.value.code == 2


# --- progress, --quiet, --timeout, --json, exit codes ----------------------


@pytest.fixture
def slow_worker(monkeypatch):
    """Use a converter that sleeps PDF2MD_TEST_DELAY seconds on 'slow*' files."""
    import slow_worker as sw

    monkeypatch.setattr(cli, "WORKER_TARGET", sw.slow_worker_main)

    def set_delay(seconds: float) -> None:
        monkeypatch.setenv("PDF2MD_TEST_DELAY", str(seconds))

    return set_delay


def test_progress_shows_position_pages_size_and_duration(pdf_factory, capsys):
    a = pdf_factory("a.pdf", "Alpha")
    b = pdf_factory("b.pdf", "Bravo")
    assert main([str(a), str(b)]) == 0
    err = capsys.readouterr().err
    assert f"[1/2] Converting {a} (1 page, " in err
    assert f"[2/2] Converting {b} (1 page, " in err
    assert f"{a} -> {a.with_suffix('.md')} (" in err
    assert "2 converted, 0 skipped, 0 failed" in err


def test_single_file_has_no_position_prefix(pdf_factory, capsys):
    pdf = pdf_factory("one.pdf")
    assert main([str(pdf)]) == 0
    err = capsys.readouterr().err
    assert f"Converting {pdf} (1 page, " in err
    assert "[1/1]" not in err


def test_quiet_hides_progress_but_keeps_errors(tmp_path, pdf_factory, capsys):
    good = pdf_factory("good.pdf")
    missing = tmp_path / "missing.pdf"
    assert main([str(good), str(missing), "-q"]) == 1
    err = capsys.readouterr().err
    assert "Converting" not in err
    assert "converted" not in err
    assert "does not exist" in err
    assert good.with_suffix(".md").exists()


def test_heartbeat_when_stderr_is_not_a_terminal(
    pdf_factory, capsys, monkeypatch, slow_worker
):
    slow_worker(0.6)
    monkeypatch.setattr(cli, "HEARTBEAT_SECONDS", 0.2)
    pdf = pdf_factory("slow.pdf")
    assert main([str(pdf)]) == 0
    err = capsys.readouterr().err
    assert f"pdf2md: still converting {pdf} (" in err
    assert "\r" not in err


def test_spinner_when_stderr_is_a_terminal(pdf_factory, monkeypatch, slow_worker):
    class FakeTTY(io.StringIO):
        encoding = "utf-8"

        def isatty(self):
            return True

    slow_worker(0.4)
    fake = FakeTTY()
    monkeypatch.setattr(sys, "stderr", fake)
    pdf = pdf_factory("slow.pdf")
    assert main([str(pdf)]) == 0
    err = fake.getvalue()
    assert "\r⠋ converting slow.pdf (" in err
    assert "still converting" not in err


def test_quiet_suppresses_heartbeat(pdf_factory, capsys, monkeypatch, slow_worker):
    slow_worker(0.5)
    monkeypatch.setattr(cli, "HEARTBEAT_SECONDS", 0.1)
    pdf = pdf_factory("slow.pdf")
    assert main([str(pdf), "--quiet"]) == 0
    assert capsys.readouterr().err == ""


def test_timeout_skips_slow_file_and_continues(pdf_factory, capsys, slow_worker):
    slow_worker(30)
    slow = pdf_factory("slow.pdf")
    fast = pdf_factory("fast.pdf")
    start = time.monotonic()
    assert main([str(slow), str(fast), "--timeout", "0.5"]) == 3
    assert time.monotonic() - start < 15
    err = capsys.readouterr().err
    assert "timed out after" in err
    assert "1 timed out" in err
    assert not slow.with_suffix(".md").exists()
    assert fast.with_suffix(".md").read_text() == "converted fast.pdf\n"


def test_timeout_wins_over_failure_exit_code(tmp_path, pdf_factory, slow_worker):
    slow_worker(30)
    slow = pdf_factory("slow.pdf")
    missing = tmp_path / "missing.pdf"
    assert main([str(slow), str(missing), "--timeout", "0.3"]) == 3


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_invalid_timeout_is_usage_error(pdf_factory, value):
    pdf = pdf_factory("x.pdf")
    with pytest.raises(SystemExit) as exc:
        main([str(pdf), "--timeout", value])
    assert exc.value.code == 2


def test_json_reports_every_file(tmp_path, pdf_factory, capsys):
    good = pdf_factory("good.pdf", "Alpha")
    kept = pdf_factory("kept.pdf")
    kept.with_suffix(".md").write_text("old")
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    missing = tmp_path / "missing.pdf"

    code = main([str(good), str(kept), str(bad), str(missing), "--json"])
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert out["exit_code"] == 1
    assert out["summary"] == {
        "converted": 1, "skipped": 1, "failed": 2, "timeout": 0
    }
    by_input = {r["input"]: r for r in out["files"]}
    assert by_input[str(good)]["status"] == "converted"
    assert by_input[str(good)]["output"] == str(good.with_suffix(".md"))
    assert by_input[str(good)]["pages"] == 1
    assert by_input[str(good)]["seconds"] >= 0
    assert by_input[str(kept)]["status"] == "skipped"
    assert by_input[str(bad)]["status"] == "failed"
    assert "PDF header" in by_input[str(bad)]["error"]
    assert by_input[str(missing)]["error"] == "does not exist"


def test_json_reports_timeout(pdf_factory, capsys, slow_worker):
    slow_worker(30)
    slow = pdf_factory("slow.pdf")
    assert main([str(slow), "--json", "--timeout", "0.3"]) == 3
    out = json.loads(capsys.readouterr().out)
    (entry,) = out["files"]
    assert entry["status"] == "timeout"
    assert entry["output"] is None
    assert out["summary"]["timeout"] == 1


def test_json_for_empty_folder(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert main([str(tmp_path / "empty"), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "files": [],
        "summary": {"converted": 0, "skipped": 0, "failed": 0, "timeout": 0},
        "exit_code": 1,
    }


def test_json_and_stdout_are_exclusive(pdf_factory):
    pdf = pdf_factory("x.pdf")
    with pytest.raises(SystemExit) as exc:
        main([str(pdf), "--json", "--stdout"])
    assert exc.value.code == 2


def test_help_explains_progress_exit_codes_and_agents(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for text in ("--quiet", "--timeout SECONDS", "--json", "progress:",
                 "still converting", "exit codes:", "for scripts and AI agents:"):
        assert text in out


# --- --max-chars -------------------------------------------------------------


def test_max_chars_limit_fails_with_hint(pdf_factory, capsys):
    pdf = pdf_factory("long.pdf", "This line is longer than the tiny limit")
    assert main([str(pdf), "--max-chars", "10"]) == 1
    err = capsys.readouterr().err
    assert "character limit exceeded" in err
    assert "limit: 10 characters; raise it with --max-chars" in err
    assert not pdf.with_suffix(".md").exists()


def test_max_chars_hint_in_json(pdf_factory, capsys):
    pdf = pdf_factory("long.pdf", "This line is longer than the tiny limit")
    assert main([str(pdf), "--max-chars", "10", "--json"]) == 1
    (entry,) = json.loads(capsys.readouterr().out)["files"]
    assert entry["status"] == "failed"
    assert "raise it with --max-chars" in entry["error"]


def test_max_chars_large_enough_converts(pdf_factory):
    pdf = pdf_factory("ok.pdf", "Short text")
    assert main([str(pdf), "--max-chars", "1k"]) == 0
    assert "Short text" in pdf.with_suffix(".md").read_text()


@pytest.mark.parametrize(
    "value, expected",
    [("500", 500), ("500k", 500_000), ("50M", 50_000_000), ("2.5m", 2_500_000),
     ("1_000", 1_000)],
)
def test_char_count_parsing(value, expected):
    assert cli._char_count(value) == expected


@pytest.mark.parametrize("value", ["0", "-5", "abc", "10x"])
def test_invalid_max_chars_is_usage_error(pdf_factory, value):
    pdf = pdf_factory("x.pdf")
    with pytest.raises(SystemExit) as exc:
        main([str(pdf), "--max-chars", value])
    assert exc.value.code == 2


def test_help_documents_max_chars(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "--max-chars N" in out
    assert "default: 25M" in out
