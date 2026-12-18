"""Catalog rows loaded from the checked-in TOML file."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

_CATALOG_PATH = Path(__file__).resolve().parents[1] / "catalog" / "parts.toml"
_POWER_ROLES = {"power_ground", "power_5v", "power_3v3", "power_flag"}


class CatalogPart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    symbol_lib_id: str = Field(min_length=1)
    footprint_lib_id: str = ""
    placeable: bool
    keywords: list[str]

    def model_post_init(self, _context: object) -> None:
        if ":" not in self.symbol_lib_id:
            raise ValueError(f"{self.id} symbol_lib_id must be Library:Name")
        if self.placeable and ":" not in self.footprint_lib_id:
            raise ValueError(f"{self.id} needs a footprint_lib_id")
        if not self.placeable:
            if self.role not in _POWER_ROLES:
                raise ValueError("placeable is false only for the four power symbols")
            if self.footprint_lib_id:
                raise ValueError("power symbols have an empty footprint")


def catalog_path() -> Path:
    return _CATALOG_PATH


@lru_cache(maxsize=1)
def load_catalog() -> tuple[CatalogPart, ...]:
    raw = tomllib.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    parts = tuple(CatalogPart.model_validate(row) for row in raw["part"])
    ids = [part.id for part in parts]
    if len(ids) != len(set(ids)):
        raise ValueError("catalog ids must be unique")
    if not 15 <= len(parts) <= 20:
        raise ValueError(f"catalog must have 15 to 20 rows, found {len(parts)}")
    return parts


def catalog_by_id() -> dict[str, CatalogPart]:
    return {part.id: part for part in load_catalog()}
