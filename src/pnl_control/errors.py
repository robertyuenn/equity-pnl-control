"""The one error type raised when the tool cannot give a trustworthy answer."""

from math import isfinite
from numbers import Real


class PnlError(ValueError):
    """Stops the calculation. The message says what is wrong."""


def require_number(value: object, what: str, positive: bool = False) -> float:
    """Return value as a float, or stop if it is missing, text, True/False or infinite."""
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise PnlError(f"{what} must be a finite number, but it is {value!r}.")
    if positive and value <= 0:
        raise PnlError(f"{what} must be above zero, but it is {value!r}.")
    return float(value)
