"""Convert PDF files to Markdown using markitdown."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("pdf2md")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0"

__all__ = ["__version__"]
