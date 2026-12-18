"""The checked-in catalog resolves in the installed KiCad 10 libraries."""

from grokboard.models.catalog import load_catalog
from grokboard.toolchain import footprint_dir, symbol_dir


def _symbol_exists(lib_id: str) -> bool:
    root = symbol_dir()
    assert root is not None, "KiCad symbol directory was not found"
    library, name = lib_id.split(":", 1)
    text = (root / f"{library}.kicad_sym").read_text(encoding="utf-8", errors="ignore")
    return f'(symbol "{name}"' in text


def _footprint_exists(lib_id: str) -> bool:
    root = footprint_dir()
    assert root is not None, "KiCad footprint directory was not found"
    library, name = lib_id.split(":", 1)
    return (root / f"{library}.pretty" / f"{name}.kicad_mod").is_file()


def test_catalog_size_and_library_ids() -> None:
    parts = load_catalog()
    assert 15 <= len(parts) <= 20
    for part in parts:
        assert _symbol_exists(part.symbol_lib_id)
        if part.placeable:
            assert _footprint_exists(part.footprint_lib_id)


def test_prepared_prompts_can_be_named() -> None:
    ids = {part.id for part in load_catalog()}
    assert {"pushbutton", "led", "resistor", "p5v", "gnd"} <= ids
    assert {"regulator", "capacitor", "pin_header", "led"} <= ids
    assert {"mcu", "capacitor", "pushbutton", "led"} <= ids
