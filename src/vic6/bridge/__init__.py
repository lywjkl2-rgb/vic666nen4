"""Bridge package: hexagonal ports, FoW validator, Lua queries, and parser."""

from vic6.bridge.fow_guard import FogOfWarViolationError, validate_fow_integrity
from vic6.bridge.parser import WireParseError, parse_snapshot_wire
from vic6.bridge.ports import ActionExecutor, StateSource, TurnBridge

__all__ = [
    "ActionExecutor",
    "FogOfWarViolationError",
    "StateSource",
    "TurnBridge",
    "WireParseError",
    "parse_snapshot_wire",
    "validate_fow_integrity",
]
