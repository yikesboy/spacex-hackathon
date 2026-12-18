"""Build a KiCad schematic with kiutils. The model does not write S-expressions.

Symbols are packed on a fixed grid. Each pin gets a short wire and a local
label. Power nets also get the matching power symbol and a PWR_FLAG.
Library pins are Y-up; the sheet is Y-down, so a pin at (x, y) lands at
(symbol_x + x, symbol_y - y) before rotation.
"""

from __future__ import annotations

import copy
import uuid
from pathlib import Path

from kiutils.items.common import Effects, Font, Position, Property, TitleBlock
from kiutils.items.schitems import (
    Connection,
    HierarchicalSheetInstance,
    LocalLabel,
    Stroke,
    SymbolProjectInstance,
    SymbolProjectPath,
)
from kiutils.schematic import Schematic, SchematicSymbol
from kiutils.symbol import Symbol, SymbolLib

from grokboard.models.catalog import catalog_by_id
from grokboard.models.circuit import CircuitSpec
from grokboard.toolchain import symbol_dir
from grokboard.validate.kicad import KicadToolError, upgrade_schematic

_POWER_SYMBOLS = {"GND": "power:GND", "+5V": "power:+5V", "+3V3": "power:+3V3"}
_STUB_MM = 2.54
_PITCH_MM = 30.48


def _new_id() -> str:
    return str(uuid.uuid4())


def _font() -> Effects:
    return Effects(font=Font(height=1.27, width=1.27))


class _Libraries:
    def __init__(self) -> None:
        self._libs: dict[str, SymbolLib] = {}

    def _root(self) -> Path:
        root = symbol_dir()
        if root is None:
            raise FileNotFoundError("KiCad symbol directory was not found")
        return root

    def library(self, nickname: str) -> SymbolLib:
        if nickname not in self._libs:
            path = self._root() / f"{nickname}.kicad_sym"
            self._libs[nickname] = SymbolLib.from_file(str(path))
        return self._libs[nickname]

    def symbol(self, lib_id: str) -> Symbol:
        nickname, name = lib_id.split(":", 1)
        for entry in self.library(nickname).symbols:
            if entry.entryName == name:
                return entry
        raise KeyError(lib_id)


def _pins_of(libs: _Libraries, lib_id: str) -> list:
    symbol = libs.symbol(lib_id)
    pins = list(symbol.pins)
    for unit in symbol.units:
        pins.extend(unit.pins)
    if pins or not symbol.extends:
        return pins
    nickname = lib_id.split(":", 1)[0]
    parent = symbol.extends if ":" in symbol.extends else f"{nickname}:{symbol.extends}"
    return _pins_of(libs, parent)


def _match_pin(pins: list, key: str):
    for pin in pins:
        if str(pin.number) == str(key) or pin.name == key:
            return pin
    raise KeyError(key)


def _rotate(x: float, y: float, rotation: int) -> tuple[float, float]:
    """Rotate a Y-up library vector, then flip Y into the schematic."""
    turns = rotation % 360
    if turns == 90:
        x, y = -y, x
    elif turns == 180:
        x, y = -x, -y
    elif turns == 270:
        x, y = y, -x
    return x, -y


def _connection(px: float, py: float, angle: float, rotation: int, sx: float, sy: float):
    local_x, local_y = _rotate(px, py, rotation)
    world_x = sx + local_x
    world_y = sy + local_y
    toward = {0: (1.0, 0.0), 90: (0.0, 1.0), 180: (-1.0, 0.0), 270: (0.0, -1.0)}.get(
        int(angle) % 360, (1.0, 0.0)
    )
    body_x, body_y = _rotate(toward[0], toward[1], rotation)
    end_x = world_x - body_x * _STUB_MM
    end_y = world_y - body_y * _STUB_MM
    return world_x, world_y, end_x, end_y


def _embed(schematic: Schematic, libs: _Libraries, lib_id: str, seen: set[str]) -> None:
    if lib_id in seen:
        return
    nickname, name = lib_id.split(":", 1)
    source = libs.symbol(lib_id)
    if source.extends:
        parent = source.extends if ":" in source.extends else f"{nickname}:{source.extends}"
        _embed(schematic, libs, parent, seen)
    symbol = copy.deepcopy(source)
    symbol.libraryNickname = nickname
    symbol.entryName = name
    schematic.libSymbols.append(symbol)
    seen.add(lib_id)


def _property(key: str, value: str, x: float, y: float, prop_id: int) -> Property:
    return Property(
        key=key,
        value=value,
        id=prop_id,
        position=Position(X=x, Y=y, angle=0),
        effects=_font(),
    )


def _add_symbol(
    schematic: Schematic,
    *,
    lib_id: str,
    ref: str,
    value: str,
    footprint: str,
    x: float,
    y: float,
    rotation: int,
    on_board: bool,
    pin_numbers: list[str],
) -> None:
    symbol = SchematicSymbol()
    symbol.libId = lib_id
    symbol.position = Position(X=x, Y=y, angle=float(rotation))
    symbol.unit = 1
    symbol.inBom = on_board
    symbol.onBoard = on_board
    symbol.dnp = False
    symbol.uuid = _new_id()
    symbol.properties = [
        _property("Reference", ref, x, y - 2.54, 0),
        _property("Value", value, x, y + 2.54, 1),
        _property("Footprint", footprint, x, y + 5.08, 2),
        _property("Datasheet", "", x, y, 3),
    ]
    symbol.pins = {number: _new_id() for number in pin_numbers}
    symbol.instances = [
        SymbolProjectInstance(
            name="board",
            paths=[SymbolProjectPath(sheetInstancePath="/", reference=ref, unit=1)],
        )
    ]
    schematic.schematicSymbols.append(symbol)


def _wire_and_label(schematic: Schematic, x1: float, y1: float, x2: float, y2: float, net: str) -> None:
    schematic.graphicalItems.append(
        Connection(
            type="wire",
            points=[Position(X=x1, Y=y1), Position(X=x2, Y=y2)],
            stroke=Stroke(width=0, type="default"),
            uuid=_new_id(),
        )
    )
    schematic.labels.append(
        LocalLabel(
            text=net,
            position=Position(X=x2, Y=y2, angle=0),
            effects=_font(),
            uuid=_new_id(),
        )
    )


def pad_nets(spec: CircuitSpec) -> dict[str, dict[str, str]]:
    """Map each reference to pad-number nets so the board matches the schematic."""
    libs = _Libraries()
    catalog = catalog_by_id()
    mapped: dict[str, dict[str, str]] = {}
    for part in spec.parts:
        row = catalog[part.catalog_id]
        pins = _pins_of(libs, row.symbol_lib_id)
        by_number: dict[str, str] = {}
        for key, net_name in part.pins.items():
            pin = _match_pin(pins, key)
            by_number[str(pin.number)] = net_name
        mapped[part.ref] = by_number
    return mapped


def build_schematic(spec: CircuitSpec, destination: Path) -> Path:
    """Write ``destination``, upgrade it with ``kicad-cli``, and return the path."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    libs = _Libraries()
    catalog = catalog_by_id()
    schematic = Schematic()
    schematic.uuid = _new_id()
    schematic.generator = "grokboard"
    schematic.titleBlock = TitleBlock(title=spec.title)
    schematic.sheetInstances.append(HierarchicalSheetInstance(instancePath="/", page="1"))
    seen: set[str] = set()

    ordered = sorted(spec.parts, key=lambda part: part.ref)
    for index, part in enumerate(ordered):
        row = catalog[part.catalog_id]
        column = index % 6
        grid_row = index // 6
        sx = 25.4 + column * _PITCH_MM
        sy = 40.64 + grid_row * _PITCH_MM
        _embed(schematic, libs, row.symbol_lib_id, seen)
        pins = _pins_of(libs, row.symbol_lib_id)
        numbers = [str(pin.number) for pin in pins]
        _add_symbol(
            schematic,
            lib_id=row.symbol_lib_id,
            ref=part.ref,
            value=part.value or row.id,
            footprint=row.footprint_lib_id,
            x=sx,
            y=sy,
            rotation=0,
            on_board=True,
            pin_numbers=numbers,
        )
        for key, net_name in part.pins.items():
            pin = _match_pin(pins, key)
            angle = pin.position.angle if pin.position.angle is not None else 0
            x1, y1, x2, y2 = _connection(pin.position.X, pin.position.Y, angle, 0, sx, sy)
            _wire_and_label(schematic, x1, y1, x2, y2, net_name)

    power_names = [net.name for net in spec.nets if net.kind == "power" and net.name in _POWER_SYMBOLS]
    for index, name in enumerate(power_names):
        sx = 25.4 + index * 20.32
        sy = 40.64 + ((len(ordered) // 6) + 1) * _PITCH_MM
        for suffix, lib_id, value in (
            ("", _POWER_SYMBOLS[name], name),
            ("F", "power:PWR_FLAG", "PWR_FLAG"),
        ):
            _embed(schematic, libs, lib_id, seen)
            pins = _pins_of(libs, lib_id)
            ref = f"#PWR0{index + 1}{suffix}"
            px = sx if suffix == "" else sx + 7.62
            _add_symbol(
                schematic,
                lib_id=lib_id,
                ref=ref,
                value=value,
                footprint="",
                x=px,
                y=sy,
                rotation=0,
                on_board=False,
                pin_numbers=[str(pin.number) for pin in pins] or ["1"],
            )
            pin = pins[0]
            angle = pin.position.angle if pin.position.angle is not None else 0
            x1, y1, x2, y2 = _connection(pin.position.X, pin.position.Y, angle, 0, px, sy)
            _wire_and_label(schematic, x1, y1, x2, y2, name)

    schematic.to_file(str(destination))
    upgraded = upgrade_schematic(destination)
    if upgraded.crashed or upgraded.returncode != 0:
        detail = (upgraded.stderr or upgraded.stdout or "sch upgrade failed").strip()
        raise KicadToolError(detail[:500])
    return destination
