from __future__ import annotations

from pathlib import Path

import pytest

from pdf2md import __version__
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
