"""Existing tests used as a style reference for diff2test."""

import pytest
from sample_app.pricing import apply_discount


def test_apply_discount_standard() -> None:
    assert apply_discount(100.0, 15.0) == 85.0


def test_apply_discount_invalid_percent_raises() -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        apply_discount(100.0, 120.0)
