"""Hexagonal port interfaces separating Civ 6 I/O from decision algorithms."""

from __future__ import annotations

from typing import Protocol

from vic6.domain.actions import Action, ActionResult
from vic6.domain.state import GameState


class StateSource(Protocol):
    """Port that captures a strictly FoW-filtered GameState snapshot."""

    def capture_state(self) -> GameState: ...


class ActionExecutor(Protocol):
    """Port that executes one UI-legal Action (live FireTuner, fake sim, or dry-run)."""

    def execute(self, action: Action) -> ActionResult: ...


class TurnBridge(StateSource, ActionExecutor, Protocol):
    """Combined bidirectional game bridge."""
