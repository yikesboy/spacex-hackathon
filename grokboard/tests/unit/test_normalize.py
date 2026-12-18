"""Normalizer defaults and the refusal to invent parts."""

import pytest

from grokboard.models.circuit import (
    CircuitSpec,
    ExtraPartsForbidden,
    Outline,
    PlacedPart,
    NetSpec,
    normalize_circuit,
)


def _outline(width: float = 40, height: float = 30) -> Outline:
    return Outline(kind="rectangle", width_mm=width, height_mm=height, corner_x_mm=0, corner_y_mm=0)


def _spec(parts: list[PlacedPart], nets: list[NetSpec], **kwargs) -> CircuitSpec:
    return CircuitSpec(
        title="norm",
        layer_count=2,
        outline=_outline(kwargs.get("width", 40), kwargs.get("height", 30)),
        parts=parts,
        nets=nets,
        applied_defaults=[],
        notes=[],
    )


def test_missing_supply_defaults_to_5v() -> None:
    spec = _spec(
        [PlacedPart(ref="R1", catalog_id="resistor", value="1k", x_mm=10, y_mm=10, rotation_deg=0, pins={"1": "A", "2": "B"})],
        [
            NetSpec(name="A", kind="signal", is_ground=False),
            NetSpec(name="B", kind="signal", is_ground=False),
        ],
    )
    out = normalize_circuit(spec)
    assert any(net.name == "+5V" and net.kind == "power" for net in out.nets)
    assert any("5 V" in item for item in out.applied_defaults)


def test_regulator_defaults_to_5v_in_and_3v3_out() -> None:
    spec = _spec(
        [PlacedPart(ref="U1", catalog_id="regulator", value="reg", x_mm=15, y_mm=15, rotation_deg=0, pins={})],
        [],
    )
    out = normalize_circuit(spec)
    pins = out.parts[0].pins
    assert pins["1"] == "+5V"
    assert pins["3"] == "+3V3"
    assert any("3.3" in item and "5 V" in item for item in out.applied_defaults)


def test_led_gains_series_resistor() -> None:
    spec = _spec(
        [PlacedPart(ref="D1", catalog_id="led", value="RED", x_mm=12, y_mm=12, rotation_deg=0, pins={"2": "+5V", "1": "GND"})],
        [
            NetSpec(name="+5V", kind="power", is_ground=False),
            NetSpec(name="GND", kind="power", is_ground=True),
        ],
    )
    out = normalize_circuit(spec)
    assert any(part.catalog_id == "resistor" for part in out.parts)
    assert any("series resistor" in item for item in out.applied_defaults)


def test_ic_gains_decoupling_capacitor() -> None:
    spec = _spec(
        [PlacedPart(ref="U1", catalog_id="mcu", value="ATmega328P-P", x_mm=20, y_mm=20, rotation_deg=0, pins={"7": "+5V", "8": "GND"})],
        [
            NetSpec(name="+5V", kind="power", is_ground=False),
            NetSpec(name="GND", kind="power", is_ground=True),
        ],
    )
    out = normalize_circuit(spec)
    assert any(part.catalog_id == "capacitor" for part in out.parts)
    assert any("decoupling" in item for item in out.applied_defaults)


def test_forbid_extra_parts_refuses_additions() -> None:
    spec = _spec(
        [PlacedPart(ref="D1", catalog_id="led", value="RED", x_mm=12, y_mm=12, rotation_deg=0, pins={"2": "+5V", "1": "GND"})],
        [
            NetSpec(name="+5V", kind="power", is_ground=False),
            NetSpec(name="GND", kind="power", is_ground=True),
        ],
    )
    with pytest.raises(ExtraPartsForbidden):
        normalize_circuit(spec, forbid_extra_parts=True)


def test_missing_placement_uses_half_millimeter_grid() -> None:
    spec = _spec(
        [PlacedPart(ref="R1", catalog_id="resistor", value="1k", rotation_deg=0, pins={"1": "+5V", "2": "GND"})],
        [
            NetSpec(name="+5V", kind="power", is_ground=False),
            NetSpec(name="GND", kind="power", is_ground=True),
        ],
        width=100,
        height=80,
    )
    out = normalize_circuit(spec)
    part = next(item for item in out.parts if item.ref == "R1")
    assert part.x_mm is not None and part.y_mm is not None
    assert part.x_mm * 2 == pytest.approx(round(part.x_mm * 2))
    assert part.y_mm * 2 == pytest.approx(round(part.y_mm * 2))
    assert part.x_mm >= 2
    assert part.y_mm >= 2
    assert part.x_mm <= out.outline.width_mm - 2
    assert part.y_mm <= out.outline.height_mm - 2
    assert out.outline.width_mm <= 100
    assert out.outline.height_mm <= 80
