"""Secondary Python-side Fog-of-War (FoW) defense-in-depth validator.

All map/unit/city/player queries are first filtered at the Lua 5.1 source choke-point.
This module independently verifies that zero hidden data leaked into a GameState.
"""

from __future__ import annotations

from vic6.domain.state import GameState, TileVisibility


class FogOfWarViolationError(RuntimeError):
    """Raised when any hidden/unrevealed data leaks into a GameState."""


def validate_fow_integrity(state: GameState) -> None:
    """Strictly assert that GameState contains zero Fog-of-War violations."""
    violations: list[str] = []

    # 1. No UNREVEALED tiles allowed anywhere in tiles map.
    for coord_key, tile in state.tiles.items():
        if tile.visibility == TileVisibility.UNREVEALED:
            violations.append(f"UNREVEALED tile leaked at {coord_key}")

    # 2. Every visible enemy unit must occupy a tile with visibility == VISIBLE.
    for enemy_unit in state.visible_enemy_units:
        if enemy_unit.owner_id == state.empire.player_id:
            continue
        t = state.tile_at(enemy_unit.coord)
        if t is None or t.visibility != TileVisibility.VISIBLE:
            vis_str = t.visibility.value if t is not None else "MISSING"
            violations.append(
                f"Enemy unit {enemy_unit.unit_id} ({enemy_unit.unit_type}) at "
                f"({enemy_unit.coord.x},{enemy_unit.coord.y}) leaked on {vis_str} tile"
            )

    # 3. Every revealed foreign city must occupy a tile with visibility in {REVEALED, VISIBLE}.
    for foreign_city in state.revealed_foreign_cities:
        if foreign_city.owner_id == state.empire.player_id:
            continue
        t = state.tile_at(foreign_city.coord)
        if t is None or t.visibility == TileVisibility.UNREVEALED:
            violations.append(
                f"Foreign city '{foreign_city.name}' at "
                f"({foreign_city.coord.x},{foreign_city.coord.y}) leaked without revealed tile"
            )

    # 4. Unmet major players must not leak private metrics or secret society identity.
    for player in state.players:
        if player.player_id == state.empire.player_id or not player.is_major:
            continue
        if not player.is_met and (
            player.science_per_turn > 0
            or player.culture_per_turn > 0
            or player.military_strength > 0
            or player.cities_count > 0
            or player.secret_society is not None
        ):
            violations.append(
                f"Unmet player {player.player_id} ({player.leader_type}) leaked hidden stats"
            )

    if violations:
        raise FogOfWarViolationError("; ".join(violations))
