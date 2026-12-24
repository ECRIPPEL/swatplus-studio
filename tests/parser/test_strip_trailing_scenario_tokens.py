"""Unit tests for :func:`strip_trailing_scenario_tokens`.

Only ``basin_wb_aa.txt`` carries a trailing block: ``basin_output.f90``
writes ``bwb_a, cal_sim, cal_adj`` (format 103), where ``cal_sim`` is a
free-text label (``" Original Simulation"`` by default, e.g.
``" first esco adj "`` during soft calibration) and ``cal_adj`` one
number. The helper splits that block off only when it is really there.
"""

from __future__ import annotations

from swatplus_studio.parser.outputs._base import strip_trailing_scenario_tokens

_IDS = ("365", "12", "31", "1989", "1", "1", "basin")


def test_default_label_is_stripped() -> None:
    """Real URU shape: physical fields + ``Original Simulation 0.000``."""
    tokens = [*_IDS, "1.25", "0.4", "Original", "Simulation", "0.000"]
    declared, trailing = strip_trailing_scenario_tokens(tokens, data_width=9)
    assert declared == (*_IDS, "1.25", "0.4")
    assert trailing == ("Original", "Simulation", "0.000")


def test_soft_calibration_label_of_any_length_is_stripped() -> None:
    """``cal_sim`` spans as many tokens as the label has words."""
    tokens = [*_IDS, "1.25", "0.4", "first", "lai", "potential", "adj", "-0.150"]
    declared, trailing = strip_trailing_scenario_tokens(tokens, data_width=9)
    assert declared == (*_IDS, "1.25", "0.4")
    assert trailing == ("first", "lai", "potential", "adj", "-0.150")


def test_label_starting_with_digits_is_still_a_label() -> None:
    """``" 1st epco adj "`` (calsoft_plant.f90) is not a number."""
    tokens = [*_IDS, "1.25", "1st", "epco", "adj", "0.020"]
    declared, trailing = strip_trailing_scenario_tokens(tokens, data_width=8)
    assert declared == (*_IDS, "1.25")
    assert trailing == ("1st", "epco", "adj", "0.020")


def test_row_without_block_is_unchanged() -> None:
    tokens = [*_IDS, "1.25", "0.4"]
    assert strip_trailing_scenario_tokens(tokens, data_width=9) == (tuple(tokens), ())


def test_lone_number_after_physicals_is_not_a_block() -> None:
    """A label is mandatory; one extra number could be an undeclared column."""
    tokens = [*_IDS, "1.25", "0.4", "7.5"]
    assert strip_trailing_scenario_tokens(tokens, data_width=9) == (tuple(tokens), ())


def test_numeric_token_inside_label_is_not_a_block() -> None:
    """Extra physical values before the label mean the row is malformed."""
    tokens = [*_IDS, "1.25", "0.4", "9.9", "Original", "Simulation", "0.000"]
    assert strip_trailing_scenario_tokens(tokens, data_width=9) == (tuple(tokens), ())


def test_text_values_in_header_slots_are_not_a_block() -> None:
    """``plant_cov`` / ``mgt_ops`` words end in text, not in ``cal_adj``."""
    tokens = [*_IDS, "1.25", "0.4", "agrl", "null"]
    assert strip_trailing_scenario_tokens(tokens, data_width=9) == (tuple(tokens), ())


def test_overflow_asterisks_are_not_a_number() -> None:
    tokens = [*_IDS, "1.25", "0.4", "Original", "Simulation", "*****************"]
    assert strip_trailing_scenario_tokens(tokens, data_width=9) == (tuple(tokens), ())
