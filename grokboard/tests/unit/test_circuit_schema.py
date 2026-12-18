"""Schema rejects designs the builders must not compile."""

import pytest
from pydantic import ValidationError

from grokboard.models.circuit import CircuitSpec


def _payload() -> dict:
    return {
        "title": "button-led",
        "layer_count": 2,
        "outline": {
            "kind": "rectangle",
            "width_mm": 40,
            "height_mm": 30,
            "corner_x_mm": 0,
            "corner_y_mm": 0,
        },
        "parts": [
            {
                "ref": "R1",
                "catalog_id": "resistor",
                "value": "1k",
                "x_mm": 10,
                "y_mm": 10,
                "rotation_deg": 0,
                "pins": {"1": "N1", "2": "GND"},
            }
        ],
        "nets": [
            {"name": "N1", "kind": "signal", "is_ground": False},
            {"name": "GND", "kind": "power", "is_ground": True},
        ],
        "applied_defaults": [],
        "notes": [],
    }


def test_valid_spec_loads() -> None:
    CircuitSpec.model_validate(_payload())


def test_power_symbol_parts_are_dropped() -> None:
    payload = _payload()
    payload["parts"].append(
        {
            "ref": "P1",
            "catalog_id": "p5v",
            "value": "+5V",
            "x_mm": 4,
            "y_mm": 4,
            "rotation_deg": 0,
            "pins": {},
        }
    )
    spec = CircuitSpec.model_validate(payload)
    assert [part.catalog_id for part in spec.parts] == ["resistor"]
    assert "power symbols are added by the builder" in spec.notes


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("parts", 0, "catalog_id"), "not-a-real-part"),
        (("layer_count",), 4),
        (("outline", "kind"), "circle"),
        (("outline", "width_mm"), 101),
        (("outline", "height_mm"), 81),
        (("parts", 0, "rotation_deg"), 45),
    ],
)
def test_schema_rejects(path: tuple, value: object) -> None:
    payload = _payload()
    cursor = payload
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value
    with pytest.raises(ValidationError):
        CircuitSpec.model_validate(payload)
