"""Circuit documents the model may return and the builders consume."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from grokboard.models.catalog import catalog_by_id

_NET_NAME = re.compile(r"^[A-Za-z_+][A-Za-z0-9_+./-]*$")
_REF = re.compile(r"^(#?[A-Za-z]+)(\d+)$")
_FORBID_EXTRA = re.compile(
    r"(no extra parts|do not add|don't add|dont add|without extra|forbid extra|"
    r"exactly these parts|only these parts|no additional parts|do not include extra)",
    re.IGNORECASE,
)
_POWER_NAMES = {"GND", "+5V", "+3V3"}
_ROLE_PREFIXES: dict[str, tuple[str, ...]] = {
    "resistor": ("R",),
    "capacitor": ("C",),
    "polarized_capacitor": ("C",),
    "led": ("D", "LED"),
    "diode": ("D",),
    "pushbutton": ("SW",),
    "pin_header": ("J", "P"),
    "barrel_jack": ("J",),
    "regulator": ("U",),
    "mcu": ("U",),
    "crystal": ("Y",),
    "ferrite": ("FB", "L"),
    "nmos": ("Q",),
    "mounting_hole": ("H", "MH"),
}
_IC_ROLES = {"regulator", "mcu"}


class ExtraPartsForbidden(ValueError):
    """The request forbids a supporting part the normalizer would add."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Outline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["rectangle"]
    width_mm: float = Field(gt=0, le=100)
    height_mm: float = Field(gt=0, le=80)
    corner_x_mm: float = 0
    corner_y_mm: float = 0


class PlacedPart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1)
    catalog_id: str = Field(min_length=1)
    value: str = ""
    x_mm: float | None = None
    y_mm: float | None = None
    rotation_deg: Literal[0, 90, 180, 270] = 0
    pins: dict[str, str] = Field(default_factory=dict)


class NetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    kind: Literal["signal", "power"]
    is_ground: bool = False


class CircuitSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    layer_count: Literal[2]
    outline: Outline
    parts: list[PlacedPart]
    nets: list[NetSpec]
    applied_defaults: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def drop_power_symbol_parts(cls, data: object) -> object:
        """Power symbols are catalog rows, and the builder places them."""
        if not isinstance(data, dict) or not isinstance(data.get("parts"), list):
            return data
        catalog = catalog_by_id()
        kept = []
        dropped = False
        for part in data["parts"]:
            catalog_id = part.get("catalog_id") if isinstance(part, dict) else None
            row = catalog.get(catalog_id) if isinstance(catalog_id, str) else None
            if row is not None and not row.placeable:
                dropped = True
                continue
            kept.append(part)
        if not dropped:
            return data
        data = dict(data)
        data["parts"] = kept
        notes = list(data.get("notes") or [])
        notes.append("power symbols are added by the builder")
        data["notes"] = notes
        return data

    @model_validator(mode="after")
    def parts_match_catalog_and_nets(self) -> CircuitSpec:
        catalog = catalog_by_id()
        seen_refs: set[str] = set()
        for part in self.parts:
            if part.ref in seen_refs:
                raise ValueError(f"duplicate reference {part.ref}")
            seen_refs.add(part.ref)
            row = catalog.get(part.catalog_id)
            if row is None or not row.placeable:
                raise ValueError(f"unknown catalog id {part.catalog_id}")
            match = _REF.match(part.ref)
            if match is None:
                raise ValueError(f"illegal reference {part.ref}")
            allowed = _ROLE_PREFIXES.get(row.role, ())
            if match.group(1) not in allowed:
                raise ValueError(f"reference {part.ref} does not match role {row.role}")
        names = [net.name for net in self.nets]
        if len(names) != len(set(names)):
            raise ValueError("net names must be unique")
        known = set(names)
        for net in self.nets:
            if _NET_NAME.match(net.name) is None:
                raise ValueError(f"illegal KiCad net name {net.name}")
            if net.name in _POWER_NAMES and net.kind != "power":
                raise ValueError(f"power net {net.name} must use kind power")
            if net.kind == "power" and net.name not in _POWER_NAMES:
                raise ValueError("power nets use GND, +5V, or +3V3")
            if net.is_ground != (net.name == "GND"):
                raise ValueError("is_ground is true only for GND")
        used: set[str] = set()
        for part in self.parts:
            for pin, net_name in part.pins.items():
                if not pin:
                    raise ValueError(f"{part.ref} has an empty pin name")
                if net_name not in known:
                    raise ValueError(f"{part.ref} pin {pin} names unknown net {net_name}")
                used.add(net_name)
        for net in self.nets:
            if net.kind == "signal" and net.name not in used:
                raise ValueError(f"signal net {net.name} is not connected")
        return self


class DesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    forbid_extra_parts: bool = False

    @model_validator(mode="before")
    @classmethod
    def refuse_extra_when_the_text_says_so(cls, data: object) -> object:
        if isinstance(data, dict):
            text = data.get("text") or ""
            if isinstance(text, str) and _FORBID_EXTRA.search(text):
                data = dict(data)
                data["forbid_extra_parts"] = True
        return data

    @field_validator("text")
    @classmethod
    def text_starts_a_run(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("empty text never starts a run")
        return value


class RequestDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted: bool
    reason: str = Field(min_length=1)
    circuit: CircuitSpec | None = None

    @model_validator(mode="after")
    def branch_is_complete(self) -> RequestDecision:
        if self.accepted and self.circuit is None:
            raise ValueError("an accepted decision includes a circuit")
        if not self.accepted and self.circuit is not None:
            raise ValueError("a refused decision has no circuit")
        return self


def _snap(value: float) -> float:
    return round(round(value / 0.5) * 0.5, 4)


def _next_ref(parts: list[PlacedPart], prefix: str) -> str:
    used: set[int] = set()
    for part in parts:
        match = _REF.match(part.ref)
        if match and match.group(1) == prefix:
            used.add(int(match.group(2)))
    number = 1
    while number in used:
        number += 1
    return f"{prefix}{number}"


def _ensure_power(spec: CircuitSpec, name: str) -> None:
    for net in spec.nets:
        if net.name == name:
            net.kind = "power"
            net.is_ground = name == "GND"
            return
    spec.nets.append(NetSpec(name=name, kind="power", is_ground=name == "GND"))


def _ensure_signal(spec: CircuitSpec, name: str) -> None:
    if any(net.name == name for net in spec.nets):
        return
    spec.nets.append(NetSpec(name=name, kind="signal", is_ground=False))


def _cathode_key(pins: dict[str, str]) -> str | None:
    for key in ("1", "K", "C", "k"):
        if key in pins:
            return key
    if pins:
        return next(iter(pins))
    return None


def normalize_circuit(spec: CircuitSpec, *, forbid_extra_parts: bool = False) -> CircuitSpec:
    """Apply supply, regulator, and safety-part defaults. Record every change."""
    spec = spec.model_copy(deep=True)
    catalog = catalog_by_id()

    if not any(net.kind == "power" and net.name == "+5V" for net in spec.nets):
        _ensure_power(spec, "+5V")
        _ensure_power(spec, "GND")
        spec.applied_defaults.append("supply defaulted to 5 V")

    for part in spec.parts:
        if part.catalog_id != "regulator":
            continue
        names = set(part.pins.values())
        if "+5V" in names and "+3V3" in names:
            continue
        _ensure_power(spec, "+5V")
        _ensure_power(spec, "+3V3")
        _ensure_power(spec, "GND")
        part.pins = {"1": "+5V", "2": "GND", "3": "+3V3"}
        spec.applied_defaults.append("regulator defaulted to 5 V in and 3.3 V out")

    leds = [part for part in spec.parts if part.catalog_id == "led"]
    resistor_count = sum(1 for part in spec.parts if part.catalog_id == "resistor")
    ics = [
        part
        for part in spec.parts
        if catalog[part.catalog_id].role in _IC_ROLES
    ]
    has_capacitor = any(
        part.catalog_id in {"capacitor", "polarized_capacitor"} for part in spec.parts
    )
    needs: list[str] = []
    if len(leds) > resistor_count:
        needs.append("a series resistor for the LED")
    if ics and not has_capacitor:
        needs.append("a decoupling capacitor for the IC")
    if needs and forbid_extra_parts:
        joined = " and ".join(needs)
        raise ExtraPartsForbidden(
            f"Cannot add {joined} because the request forbids extra parts."
        )

    for led in leds[resistor_count:]:
        key = _cathode_key(led.pins)
        if key is None:
            led.pins = {"2": "+5V", "1": f"{led.ref}_R"}
            key = "1"
            _ensure_power(spec, "+5V")
        old = led.pins[key]
        new_net = f"{led.ref}_R"
        led.pins[key] = new_net
        _ensure_signal(spec, new_net)
        if old not in {net.name for net in spec.nets}:
            _ensure_power(spec, "GND")
            old = "GND"
        ref = _next_ref(spec.parts, "R")
        spec.parts.append(
            PlacedPart(
                ref=ref,
                catalog_id="resistor",
                value="330",
                rotation_deg=0,
                pins={"1": new_net, "2": old},
            )
        )
        spec.applied_defaults.append(f"added series resistor {ref} for {led.ref}")

    if ics and not has_capacitor:
        ic = ics[0]
        if catalog[ic.catalog_id].role == "regulator":
            supply = "+3V3"
        else:
            supply = "+5V"
        _ensure_power(spec, supply)
        _ensure_power(spec, "GND")
        ref = _next_ref(spec.parts, "C")
        spec.parts.append(
            PlacedPart(
                ref=ref,
                catalog_id="capacitor",
                value="100n",
                rotation_deg=0,
                pins={"1": supply, "2": "GND"},
            )
        )
        spec.applied_defaults.append(f"added decoupling capacitor {ref} for {ic.ref}")

    _fill_placement(spec)
    used = {net_name for part in spec.parts for net_name in part.pins.values()}
    spec.nets = [net for net in spec.nets if net.kind == "power" or net.name in used]
    return CircuitSpec.model_validate(spec.model_dump())


def _fill_placement(spec: CircuitSpec) -> None:
    outline = spec.outline
    if outline.width_mm < 4:
        outline.width_mm = min(100.0, 40.0)
        spec.applied_defaults.append("outline width expanded to keep a 2 mm margin")
    if outline.height_mm < 4:
        outline.height_mm = min(80.0, 30.0)
        spec.applied_defaults.append("outline height expanded to keep a 2 mm margin")
    cursor_x = outline.corner_x_mm + 2
    cursor_y = outline.corner_y_mm + 2
    max_x = outline.corner_x_mm + outline.width_mm - 2
    max_y = outline.corner_y_mm + outline.height_mm - 2
    for part in spec.parts:
        if part.x_mm is not None and part.y_mm is not None:
            continue
        part.x_mm = _snap(min(max(cursor_x, outline.corner_x_mm + 2), max_x))
        part.y_mm = _snap(min(max(cursor_y, outline.corner_y_mm + 2), max_y))
        spec.applied_defaults.append(
            f"filled missing placement for {part.ref} on a 0.5 mm grid"
        )
        cursor_x = part.x_mm + 10
        if cursor_x > max_x:
            cursor_x = outline.corner_x_mm + 2
            cursor_y = part.y_mm + 10
