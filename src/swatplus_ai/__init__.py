"""SWAT+ai — open-source AI assistant for SWAT+ modelers."""

from importlib import metadata as _metadata

try:
    __version__: str = _metadata.version("swatplus-ai")
except _metadata.PackageNotFoundError:
    # Imported from a source tree that was never installed (no dist-info).
    __version__ = "0+unknown"
