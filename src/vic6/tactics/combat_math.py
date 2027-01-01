"""Exact Civilization VI 1UPT hex combat physics, movement costs, ZoC, LoS, and siege rules.

Centralizes tactical ground truth so both the offline Combat Arena simulator and the
live Beam-Search Tactical Combat Solver share identical rules.
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.hex_grid import HexCoord, hex_distance, hex_line
from vic6.domain.state import GameState, TileState, UnitState
from vic6.rules.formulas import (
    DamageRange,
    effective_defender_cs,
    expected_combat_damage,
    hp_damage_cs_penalty,
)

# Unit promotion classes that project Zone of Control (ZoC) to adjacent hexes.
_ZOC_PROJECTING_CLASSES: frozenset[str] = frozenset(
    {
        "PROMOTION_CLASS_MELEE",
        "PROMOTION_CLASS_ANTI_CAVALRY",
        "PROMOTION_CLASS_LIGHT_CAVALRY",
        "PROMOTION_CLASS_HEAVY_CAVALRY",
        "PROMOTION_CLASS_NAVAL_MELEE",
        "PROMOTION_CLASS_RECON",
    }
)

# Classes that ignore enemy Zone of Control when moving.
_ZOC_IGNORING_CLASSES: frozenset[str] = frozenset(
    {
        "PROMOTION_CLASS_LIGHT_CAVALRY",
        "PROMOTION_CLASS_HEAVY_CAVALRY",
    }
)


@dataclass(frozen=True, slots=True)
class CombatExchangePreview:
    """Exact preview of a single melee or ranged attack."""

    attacker_id: int
    defender_id: int
    is_ranged: bool
    attacker_effective_cs: float
    defender_effective_cs: float
    damage_to_defender: DamageRange
    damage_to_attacker: DamageRange
    kill_probability: float
    attacker_death_probability: float


def is_rough_terrain(tile: TileState) -> bool:
    """Return True if a land tile costs 2 movement (Hills, Woods, Rainforest, Marsh)."""
    if tile.is_hills:
        return True
    return tile.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE", "FEATURE_MARSH"}


def tile_movement_cost(tile: TileState, *, is_naval: bool = False) -> float | None:
    """Return Civ 6 movement cost to enter `tile`, or None if impassable."""
    if tile.is_mountain:
        return None
    if is_naval:
        return 1.0 if tile.is_water else None
    if tile.is_water:
        return None
    return 2.0 if is_rough_terrain(tile) else 1.0


def tile_defense_bonus(tile: TileState) -> int:
    """Exact terrain defense bonus (+3 Hills, +3 Woods/Rainforest, -2 Marsh)."""
    bonus = 0
    if tile.is_hills:
        bonus += 3
    if tile.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE"}:
        bonus += 3
    elif tile.feature == "FEATURE_MARSH":
        bonus -= 2
    return bonus


def is_ranged_unit(unit: UnitState) -> bool:
    return unit.ranged_strength > 0 or unit.bombard_strength > 0 or unit.attack_range >= 1


def unit_attack_range(unit: UnitState) -> int:
    if unit.attack_range > 0:
        return unit.attack_range
    if unit.ranged_strength > 0 or unit.bombard_strength > 0:
        return 1 if unit.unit_type == "UNIT_SLINGER" else 2
    return 0


def projects_zoc(unit: UnitState) -> bool:
    if unit.is_civilian or unit.is_religious:
        return False
    if unit.ranged_strength > 0 and unit.combat_strength <= unit.ranged_strength:
        return False
    return unit.unit_class in _ZOC_PROJECTING_CLASSES


def ignores_zoc(unit: UnitState) -> bool:
    return unit.unit_class in _ZOC_IGNORING_CLASSES


def hex_in_enemy_zoc(
    coord: HexCoord,
    enemies: list[UnitState] | tuple[UnitState, ...],
    *,
    map_width: int,
    wrap_x: bool = True,
) -> bool:
    """Return True if `coord` is adjacent to any enemy unit projecting ZoC."""
    for enemy in enemies:
        if not projects_zoc(enemy):
            continue
        if hex_distance(coord, enemy.coord, map_width=map_width, wrap_x=wrap_x) == 1:
            return True
    return False


def has_ranged_line_of_sight(
    attacker_coord: HexCoord,
    target_coord: HexCoord,
    tiles: dict[tuple[int, int], TileState],
    *,
    map_width: int,
    map_height: int,
    wrap_x: bool = True,
) -> bool:
    """Check Civ 6 ranged Line-of-Sight (LoS) along `hex_line(attacker, target)`.

    Rules:
    - Distance 1: always clear.
    - Intermediate hexes: Mountains always block. On flatland, Hills or Woods/Rainforest
      block. From Hills, only Mountains or combined Hills+Woods/Rainforest block.
    """
    dist = hex_distance(attacker_coord, target_coord, map_width=map_width, wrap_x=wrap_x)
    if dist <= 1:
        return True

    att_tile = tiles.get((attacker_coord.x, attacker_coord.y))
    att_on_hills = att_tile.is_hills if att_tile is not None else False

    path = list(
        hex_line(
            attacker_coord,
            target_coord,
            map_width=map_width,
            map_height=map_height,
            wrap_x=wrap_x,
        )
    )
    for mid in path[1:-1]:
        t = tiles.get((mid.x, mid.y))
        if t is None:
            continue
        if t.is_mountain:
            return False
        has_trees = t.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE"}
        if att_on_hills:
            if t.is_hills and has_trees:
                return False
        elif t.is_hills or has_trees:
            return False
    return True


def _linear_kill_probability(dmg: DamageRange, target_hp: int) -> float:
    """Probability that uniform damage in [min_damage, max_damage] kills `target_hp`."""
    if target_hp <= 0 or dmg.min_damage >= target_hp:
        return 1.0
    if dmg.max_damage < target_hp:
        return 0.0
    span = max(1e-6, dmg.max_damage - dmg.min_damage)
    return max(0.0, min(1.0, (dmg.max_damage - target_hp) / span))


def count_adjacent_allies(
    target: HexCoord,
    allies: list[UnitState] | tuple[UnitState, ...],
    *,
    exclude_unit_id: int,
    map_width: int,
    wrap_x: bool = True,
) -> int:
    """Count friendly non-civilian combat units adjacent to `target` (flanking / support)."""
    cnt = 0
    for u in allies:
        if u.unit_id == exclude_unit_id or u.is_civilian or u.is_religious or u.hp <= 0:
            continue
        if hex_distance(u.coord, target, map_width=map_width, wrap_x=wrap_x) == 1:
            cnt += 1
    return cnt


def is_across_river(a: HexCoord, b: HexCoord, tiles: dict[tuple[int, int], TileState]) -> bool:
    """Approximate river-crossing detection when both adjacent plots border a river."""
    ta = tiles.get((a.x, a.y))
    tb = tiles.get((b.x, b.y))
    if ta is None or tb is None:
        return False
    if ta.river_edges and tb.river_edges:
        return True
    return ta.is_river_adjacent and tb.is_river_adjacent


def preview_combat(
    attacker: UnitState,
    defender: UnitState,
    *,
    attacker_pos: HexCoord,
    all_friendly: list[UnitState] | tuple[UnitState, ...],
    all_enemies: list[UnitState] | tuple[UnitState, ...],
    tiles: dict[tuple[int, int], TileState],
    map_width: int,
    wrap_x: bool = True,
    defender_is_deity_ai: bool = True,
    is_ranged: bool = False,
) -> CombatExchangePreview:
    """Compute exact Civ 6 expected melee or ranged combat exchange."""
    def_tile = tiles.get((defender.coord.x, defender.coord.y))
    is_hills = def_tile.is_hills if def_tile is not None else False
    has_trees = (
        def_tile.feature in {"FEATURE_FOREST", "FEATURE_JUNGLE"} if def_tile is not None else False
    )
    river = (
        False
        if is_ranged
        else is_across_river(attacker_pos, defender.coord, tiles)
    )

    flank_allies = (
        0
        if is_ranged
        else count_adjacent_allies(
            defender.coord,
            all_friendly,
            exclude_unit_id=attacker.unit_id,
            map_width=map_width,
            wrap_x=wrap_x,
        )
    )
    support_enemies = count_adjacent_allies(
        defender.coord,
        all_enemies,
        exclude_unit_id=defender.unit_id,
        map_width=map_width,
        wrap_x=wrap_x,
    )

    base_att_cs = float(attacker.ranged_strength if is_ranged else attacker.combat_strength)
    att_cs = base_att_cs + hp_damage_cs_penalty(attacker.hp, attacker.max_hp) + 2.0 * flank_allies

    def_cs = effective_defender_cs(
        float(defender.combat_strength),
        current_hp=defender.hp,
        is_hills=is_hills,
        has_woods_or_rainforest=has_trees,
        across_river=river,
        fortified_turns=defender.fortified_turns,
        adjacent_friendly_support=support_enemies,
        is_deity_ai=defender_is_deity_ai,
    )
    if def_tile is not None and def_tile.feature == "FEATURE_MARSH":
        def_cs -= 2.0

    dmg_to_def = expected_combat_damage(att_cs, def_cs, defender_hp=defender.hp)

    if is_ranged or defender.is_civilian:
        dmg_to_att = DamageRange(0.0, 0.0, 0.0, guaranteed_kill=False, expected_kill=False)
    else:
        dmg_to_att = expected_combat_damage(def_cs, att_cs, defender_hp=attacker.hp)

    return CombatExchangePreview(
        attacker_id=attacker.unit_id,
        defender_id=defender.unit_id,
        is_ranged=is_ranged,
        attacker_effective_cs=round(att_cs, 2),
        defender_effective_cs=round(def_cs, 2),
        damage_to_defender=dmg_to_def,
        damage_to_attacker=dmg_to_att,
        kill_probability=round(_linear_kill_probability(dmg_to_def, defender.hp), 4),
        attacker_death_probability=round(_linear_kill_probability(dmg_to_att, attacker.hp), 4),
    )


def reachable_hexes(
    unit: UnitState,
    state: GameState,
    *,
    occupied: set[HexCoord],
) -> dict[HexCoord, float]:
    """Compute all single-turn reachable destination hexes with remaining movement points.

    Honors exact Civ 6 terrain movement costs and Zone of Control (ZoC) stopping.
    """
    if unit.moves_remaining <= 0:
        return {unit.coord: 0.0}

    is_naval = "NAVAL" in unit.unit_class
    best_rem: dict[HexCoord, float] = {unit.coord: unit.moves_remaining}
    frontier: list[tuple[HexCoord, float]] = [(unit.coord, unit.moves_remaining)]

    while frontier:
        curr, rem = frontier.pop(0)
        if rem <= 0:
            continue
        in_zoc_now = (not ignores_zoc(unit)) and hex_in_enemy_zoc(
            curr, state.visible_enemy_units, map_width=state.map_width, wrap_x=state.wrap_x
        )
        for nb in curr.neighbors(
            map_width=state.map_width,
            map_height=state.map_height,
            wrap_x=state.wrap_x,
        ):
            if nb in occupied and nb != unit.coord:
                continue
            tile = state.tile_at(nb)
            if tile is None:
                continue
            cost = tile_movement_cost(tile, is_naval=is_naval)
            if cost is None:
                continue
            # Civ 6 rule: a unit with full moves can always move at least 1 passable hex
            # even onto rough terrain; partial moves must cover cost.
            if rem < cost and rem < unit.max_moves:
                continue
            next_rem = max(0.0, rem - cost)
            # Moving from ZoC into ZoC stops movement immediately!
            if (
                in_zoc_now
                and not ignores_zoc(unit)
                and hex_in_enemy_zoc(
                    nb, state.visible_enemy_units, map_width=state.map_width, wrap_x=state.wrap_x
                )
            ):
                next_rem = 0.0

            prev = best_rem.get(nb, -1.0)
            if next_rem > prev:
                best_rem[nb] = next_rem
                if next_rem > 0:
                    frontier.append((nb, next_rem))

    return best_rem


def is_city_besieged_by_units(
    city_coord: HexCoord,
    attackers: list[UnitState] | tuple[UnitState, ...],
    tiles: dict[tuple[int, int], TileState],
    *,
    map_width: int,
    map_height: int,
    wrap_x: bool = True,
) -> bool:
    """Return True if all passable land tiles adjacent to `city_coord` are under attacker ZoC."""
    for nb in city_coord.neighbors(
        map_width=map_width, map_height=map_height, wrap_x=wrap_x
    ):
        t = tiles.get((nb.x, nb.y))
        if t is None or t.is_mountain or t.is_water:
            continue
        controlled = any(
            u.coord == nb
            or (
                projects_zoc(u)
                and hex_distance(u.coord, nb, map_width=map_width, wrap_x=wrap_x) == 1
            )
            for u in attackers
            if u.hp > 0
        )
        if not controlled:
            return False
    return True
