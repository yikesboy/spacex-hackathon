"""Vision output. Coordinates for new copper are intentionally absent."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class PlacementInspection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    off_board_refs: list[str] = Field(default_factory=list)
    overlap_pairs: list[tuple[str, str]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
