"""Fixed button-and-LED spec through the builders. No model calls."""

import os
from pathlib import Path

import pytest

from grokboard.models.circuit import CircuitSpec, NetSpec, Outline, PlacedPart
from grokboard.pcb.route import freerouting_jar
from grokboard.pipeline import evaluate_board
from grokboard.toolchain import kicad_cli


def _spec() -> CircuitSpec:
    return CircuitSpec(
        title="button-led",
        layer_count=2,
        outline=Outline(kind="rectangle", width_mm=50, height_mm=40, corner_x_mm=0, corner_y_mm=0),
        parts=[
            PlacedPart(
                ref="SW1",
                catalog_id="pushbutton",
                value="SW",
                x_mm=12,
                y_mm=14,
                rotation_deg=0,
                pins={"1": "+5V", "2": "SW_LED"},
            ),
            PlacedPart(
                ref="D1",
                catalog_id="led",
                value="RED",
                x_mm=26,
                y_mm=14,
                rotation_deg=0,
                pins={"2": "SW_LED", "1": "LED_R"},
            ),
            PlacedPart(
                ref="R1",
                catalog_id="resistor",
                value="330",
                x_mm=38,
                y_mm=14,
                rotation_deg=0,
                pins={"1": "LED_R", "2": "GND"},
            ),
        ],
        nets=[
            NetSpec(name="+5V", kind="power", is_ground=False),
            NetSpec(name="SW_LED", kind="signal", is_ground=False),
            NetSpec(name="LED_R", kind="signal", is_ground=False),
            NetSpec(name="GND", kind="power", is_ground=True),
        ],
        applied_defaults=[],
        notes=[],
    )


def test_button_led_builders(tmp_path: Path) -> None:
    if kicad_cli() is None or freerouting_jar() is None:
        pytest.skip("kicad-cli or FREEROUTING_JAR is absent")
    if not os.environ.get("FREEROUTING_JAR"):
        pytest.skip("kicad-cli or FREEROUTING_JAR is absent")
    outcome = evaluate_board(_spec(), tmp_path / "board")
    assert outcome["erc_errors"] == 0
    assert outcome["drc_errors"] == 0
    assert Path(outcome["render"]).is_file()
    assert outcome["defects"]["off_board"] == []
    assert outcome["defects"]["overlaps"] == []
