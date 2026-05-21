"""scihub_cli — unofficial Sci-Hub API for searching and downloading papers."""

from __future__ import annotations

from scihub_cli.client import SciHub
from scihub_cli.exceptions import (
    CaptchaNeedException,
    MirrorExhaustedError,
    PaperNotFoundError,
)

__version__ = "1.0.0"

__all__ = [
    "SciHub",
    "CaptchaNeedException",
    "MirrorExhaustedError",
    "PaperNotFoundError",
]
