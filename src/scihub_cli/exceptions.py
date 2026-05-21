"""Custom exceptions for the scihub_cli package."""


class CaptchaNeedException(Exception):
    """Sci-Hub returned a CAPTCHA instead of the paper."""


class PaperNotFoundError(Exception):
    """The requested paper was not found on Sci-Hub."""


class MirrorExhaustedError(Exception):
    """All available Sci-Hub mirrors have been tried without success."""
