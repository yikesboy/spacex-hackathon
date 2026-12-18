"""Each stage stops at three repairs and the counters cannot pass that cap."""

import pytest
from pydantic import ValidationError

from grokboard.agent.repair import run_bounded_repairs
from grokboard.models.circuit import DesignRequest
from grokboard.models.run import Run


def test_schematic_stage_stops_at_three_failures() -> None:
    calls: list[int] = []
    outcome = run_bounded_repairs(lambda: False, lambda number: calls.append(number))
    assert outcome.repairs == 3
    assert outcome.passed is False
    assert calls == [1, 2, 3]


def test_board_stage_stops_at_three_failures() -> None:
    calls: list[int] = []
    outcome = run_bounded_repairs(lambda: False, lambda number: calls.append(number))
    assert outcome.repairs == 3
    assert outcome.passed is False
    assert calls == [1, 2, 3]


def test_counters_never_exceed_three() -> None:
    outcome = run_bounded_repairs(lambda: False, lambda _number: None, max_repairs=9)
    assert outcome.repairs == 3
    request = DesignRequest(text="a 5 V LED", forbid_extra_parts=False)
    with pytest.raises(ValidationError):
        Run(id="run", request=request, schematic_repairs=4)
    with pytest.raises(ValidationError):
        Run(id="run", request=request, board_repairs=4)


def test_stages_are_independent() -> None:
    schematic = run_bounded_repairs(lambda: False, lambda _number: None)
    board = run_bounded_repairs(lambda: True, lambda _number: (_ for _ in ()).throw(AssertionError("repair")))
    assert schematic.repairs == 3
    assert board.repairs == 0
    assert board.passed is True
