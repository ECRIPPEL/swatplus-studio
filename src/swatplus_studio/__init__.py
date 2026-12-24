"""SWAT+ Studio: calibration and analysis of SWAT+ models."""

from importlib import metadata as _metadata

try:
    __version__: str = _metadata.version("swatplus-studio")
except _metadata.PackageNotFoundError:
    # Imported from a source tree that was never installed (no dist-info).
    __version__ = "0+unknown"
