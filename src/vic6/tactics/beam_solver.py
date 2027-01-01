"""1UPT Joint-Order Beam-Search Tactical Combat Solver (Stockfish-style Combat Core).

Plans coordinated multi-unit tactical turns:
  1. City garrison ranged strikes (free zero-counter damage first!)
  2. Ranged kiting & focus-fire (move-then-shoot or shoot-then-kite where legal)
  3. Melee kill-confirmation, flanking, terrain defense, and wounded retreat/heal
  4. Civilian protection & opportunistic enemy Settler/Builder capture
  5. Outputs Top-K Principal Variations (DecisionTrace) explaining *why* the sequence wins.
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.actions import (
    Action,
    CityRangedAttackAction,
    UnitAttackAction,
    UnitFortifyAction,
    UnitHealAction,
    UnitMoveAction,
    UnitRangedAttackAction,
    UnitSkipAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import CityState, GameState, TileState, UnitState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.formulas import expected_combat_damage
from vic6.tactics.combat_math import (
    has_ranged_line_of_sight,
    is_ranged_unit,
    preview_combat,
    reachable_hexes,
    tile_defense_bonus,
    unit_attack_range,
)


@dataclass(frozen=True, slots=True)
class TacticalPlanResult:
    """Complete tactical turn plan with Stockfish-style PV explanations."""

    actions: tuple[Action, ...]
    handled_unit_ids: frozenset[int]
    decision_traces: tuple[DecisionTrace, ...]
    expected_kills: float
    expected_damage_dealt: float
    expected_counter_damage: float


@dataclass(frozen=True, slots=True)
class _BeamState:
    friendly: tuple[UnitState, ...]
    enemies: tuple[UnitState, ...]
    actions: tuple[Action, ...]
    damage_dealt: float
    counter_damage: float
    kills_score: float
    death_risk_penalty: float
    score: float


def _is_tactically_engaged(
    unit: UnitState,
    enemies: tuple[UnitState, ...],
    state: GameState,
    engage_radius: int = 5,
) -> bool:
    """Return True if `unit` is within tactical combat radius of any visible hostile."""
    if not enemies:
        return False
    for e in enemies:
        if hex_distance(unit.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= engage_radius:
            return True
    return False


def _threat_exposure_at(
    coord: HexCoord,
    unit: UnitState,
    alive_enemies: tuple[UnitState, ...],
    tiles: dict[tuple[int, int], TileState],
    *,
    map_width: int,
    map_height: int,
    wrap_x: bool,
) -> float:
    """Estimate incoming enemy damage risk if `unit` ends its turn at `coord`."""
    tile = tiles.get((coord.x, coord.y))
    def_bonus = tile_defense_bonus(tile) if tile is not None else 0
    unit_def_cs = float(unit.combat_strength) + def_bonus
    exposure = 0.0

    for enemy in alive_enemies:
        if enemy.hp <= 0 or enemy.is_civilian or enemy.is_religious:
            continue
        dist = hex_distance(coord, enemy.coord, map_width=map_width, wrap_x=wrap_x)
        if is_ranged_unit(enemy):
            rng = unit_attack_range(enemy)
            if dist <= rng and has_ranged_line_of_sight(
                enemy.coord,
                coord,
                tiles,
                map_width=map_width,
                map_height=map_height,
                wrap_x=wrap_x,
            ):
                dmg = expected_combat_damage(float(enemy.ranged_strength) + 4.0, unit_def_cs)
                exposure += dmg.expected_damage * 0.85
        else:
            # Enemy melee threat: adjacent = guaranteed strike; within max_moves = likely strike
            if dist == 1:
                dmg = expected_combat_damage(float(enemy.combat_strength) + 4.0, unit_def_cs)
                mult = 1.6 if is_ranged_unit(unit) else 1.0
                exposure += dmg.expected_damage * mult
            elif dist <= max(2, int(enemy.max_moves)):
                dmg = expected_combat_damage(float(enemy.combat_strength) + 4.0, unit_def_cs)
                mult = 0.9 if is_ranged_unit(unit) else 0.45
                exposure += dmg.expected_damage * mult

    return exposure


def _city_defense_priority(
    enemy: UnitState,
    my_cities: tuple[CityState, ...],
    *,
    map_width: int,
    wrap_x: bool,
) -> float:
    """Extra targeting bonus for enemies actively threatening our cities."""
    if not my_cities:
        return 0.0
    min_dist = min(
        hex_distance(enemy.coord, c.coord, map_width=map_width, wrap_x=wrap_x) for c in my_cities
    )
    if min_dist <= 1:
        return 25.0
    if min_dist == 2:
        return 14.0
    if min_dist == 3:
        return 6.0
    return 0.0


def _score_beam_state(
    beam: _BeamState,
    state: GameState,
) -> float:
    """Global Stockfish-style tactical board evaluation for a joint multi-unit state."""
    alive_enemies = tuple(e for e in beam.enemies if e.hp > 0)
    alive_friendly = tuple(u for u in beam.friendly if u.hp > 0)

    # 1. Offensive progress: kills + focus-fire damage
    score = beam.kills_score + beam.damage_dealt * 1.15

    # Focus-fire bonus: reward low-HP surviving targets (closer to finishing next hit)
    for e in alive_enemies:
        if e.hp < 100 and not e.is_civilian:
            wounded_frac = (100 - e.hp) / 100.0
            score += 12.0 * (wounded_frac**1.6)

    # 2. Defensive preservation: counter-damage, death risk, and next-turn threat exposure
    score -= beam.counter_damage * 1.25
    score -= beam.death_risk_penalty

    for u in alive_friendly:
        if u.is_civilian:
            # Massive penalty if an unescorted civilian ends adjacent to an enemy
            escorted = any(
                f.coord == u.coord and not f.is_civilian and f.hp > 0 for f in alive_friendly
            )
            if not escorted and alive_enemies:
                min_d = min(
                    hex_distance(u.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                    for e in alive_enemies
                    if not e.is_civilian
                ) if any(not e.is_civilian for e in alive_enemies) else 99
                if min_d <= 2:
                    score -= 180.0
                elif min_d == 3:
                    score -= 60.0
            continue

        # Terrain defense & tactical positioning
        t = state.tile_at(u.coord)
        if t is not None:
            score += tile_defense_bonus(t) * (1.8 if not is_ranged_unit(u) else 1.2)
        if u.fortified_turns > 0:
            score += 6.0

        exp = _threat_exposure_at(
            u.coord,
            u,
            alive_enemies,
            state.tiles,
            map_width=state.map_width,
            map_height=state.map_height,
            wrap_x=state.wrap_x,
        )
        # Penalize expected incoming damage heavily if it risks killing our unit!
        if exp >= u.hp:
            score -= 140.0 + (exp - u.hp) * 1.5
        else:
            score -= exp * (1.15 if is_ranged_unit(u) else 0.70)

        # Mild engagement incentive for healthy combat units so they close in on foes
        if alive_enemies and u.hp >= 65:
            min_e_dist = min(
                hex_distance(u.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for e in alive_enemies
            )
            ideal_dist = unit_attack_range(u) if is_ranged_unit(u) else 1
            score -= abs(min_e_dist - ideal_dist) * 2.2

    return round(score, 3)


def _replace_unit(units: tuple[UnitState, ...], updated: UnitState) -> tuple[UnitState, ...]:
    return tuple(updated if u.unit_id == updated.unit_id else u for u in units)


class BeamCombatSolver:
    """1UPT Joint-Order Beam-Search Tactical Combat Solver."""

    def __init__(
        self,
        *,
        beam_width: int = 16,
        max_candidates_per_unit: int = 8,
        defender_is_deity_ai: bool = True,
    ) -> None:
        self.beam_width = beam_width
        self.max_candidates_per_unit = max_candidates_per_unit
        self.defender_is_deity_ai = defender_is_deity_ai

    def solve_turn(self, state: GameState) -> TacticalPlanResult:
        """Solve tactical actions for all cities and combat-engaged units in `state`."""
        enemies = tuple(state.visible_enemy_units)
        if not enemies:
            return TacticalPlanResult(
                actions=(),
                handled_unit_ids=frozenset(),
                decision_traces=(),
                expected_kills=0.0,
                expected_damage_dealt=0.0,
                expected_counter_damage=0.0,
            )

        pre_actions: list[Action] = []
        city_dmg_dealt = 0.0
        city_kills_score = 0.0
        traces: list[DecisionTrace] = []

        # Step 1: City Garrison Ranged Strikes FIRST (free zero-counter damage softens enemies!)
        for city in state.my_cities:
            if not city.can_ranged_strike:
                continue
            city_strike_cands: list[tuple[float, UnitState, float, bool]] = []
            for e in enemies:
                if e.hp <= 0 or e.is_civilian:
                    continue
                d = hex_distance(city.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                if d <= 2 and has_ranged_line_of_sight(
                    city.coord,
                    e.coord,
                    state.tiles,
                    map_width=state.map_width,
                    map_height=state.map_height,
                    wrap_x=state.wrap_x,
                ):
                    dmg = expected_combat_damage(
                        float(city.defense_strength),
                        float(e.combat_strength) + (4.0 if self.defender_is_deity_ai else 0.0),
                        defender_hp=e.hp,
                    )
                    kill_bonus = 120.0 if dmg.expected_kill else (35.0 if dmg.expected_damage >= e.hp * 0.6 else 0.0)
                    sc = dmg.expected_damage * 1.3 + kill_bonus + _city_defense_priority(
                        e, state.my_cities, map_width=state.map_width, wrap_x=state.wrap_x
                    )
                    city_strike_cands.append((sc, e, dmg.expected_damage, dmg.expected_kill))

            if city_strike_cands:
                city_strike_cands.sort(key=lambda item: item[0], reverse=True)
                _best_sc, best_e, dmg_val, killed = city_strike_cands[0]
                pre_actions.append(CityRangedAttackAction(city_id=city.city_id, target=best_e.coord))
                new_hp = max(0, round(best_e.hp - dmg_val))
                enemies = _replace_unit(enemies, best_e.model_copy(update={"hp": new_hp}))
                city_dmg_dealt += dmg_val
                if killed or new_hp == 0:
                    city_kills_score += 120.0

                c_evals = [
                    CandidateEval(
                        action=CityRangedAttackAction(city_id=city.city_id, target=e.coord),
                        score=round(sc, 2),
                        components={"expected_damage": round(dv, 1), "kill": 1.0 if kl else 0.0},
                        rationale=f"도시 포격 -> {e.unit_type}({e.coord.x},{e.coord.y}) 예상피해 {dv:.0f}"
                        + (" [킬 확정!]" if kl else ""),
                    )
                    for sc, e, dv, kl in city_strike_cands[:3]
                ]
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="TACTICS_CITY",
                        subject=f"City: {city.name}",
                        chosen=c_evals[0],
                        alternatives=tuple(c_evals[1:]),
                    )
                )

        # Step 2: Identify engaged movable friendly units & sort in optimal attack order
        # Ranged units FIRST (zero-counter soften), then healthy melee/cavalry (kill-confirm),
        # then wounded units, then civilians needing safe retreat!
        engaged_units = [
            u
            for u in state.my_units
            if u.moves_remaining > 0 and _is_tactically_engaged(u, enemies, state)
        ]
        if not engaged_units:
            return TacticalPlanResult(
                actions=tuple(pre_actions),
                handled_unit_ids=frozenset(),
                decision_traces=tuple(traces),
                expected_kills=round(city_kills_score / 120.0, 2),
                expected_damage_dealt=round(city_dmg_dealt, 1),
                expected_counter_damage=0.0,
            )

        def _unit_order_key(u: UnitState) -> tuple[int, int, int]:
            if u.is_civilian:
                return (3, 0, u.unit_id)
            if is_ranged_unit(u):
                return (0, -u.ranged_strength, u.unit_id)
            if u.hp <= 45:
                return (2, u.hp, u.unit_id)
            return (1, -u.combat_strength, u.unit_id)

        engaged_units.sort(key=_unit_order_key)

        # Step 3: Joint-Order Beam Search across all engaged units
        init_beam = _BeamState(
            friendly=tuple(state.my_units),
            enemies=enemies,
            actions=(),
            damage_dealt=city_dmg_dealt,
            counter_damage=0.0,
            kills_score=city_kills_score,
            death_risk_penalty=0.0,
            score=0.0,
        )
        beams: list[_BeamState] = [
            _BeamState(
                friendly=init_beam.friendly,
                enemies=init_beam.enemies,
                actions=(),
                damage_dealt=city_dmg_dealt,
                counter_damage=0.0,
                kills_score=city_kills_score,
                death_risk_penalty=0.0,
                score=_score_beam_state(init_beam, state),
            )
        ]

        for unit_template in engaged_units:
            next_beams: list[_BeamState] = []
            for b in beams:
                curr_unit = next(
                    (u for u in b.friendly if u.unit_id == unit_template.unit_id and u.hp > 0),
                    None,
                )
                if curr_unit is None:
                    next_beams.append(b)
                    continue
                expanded = self._expand_unit_in_beam(curr_unit, b, state)
                next_beams.extend(expanded)

            # Prune to top `beam_width` distinct states
            next_beams.sort(key=lambda nb: nb.score, reverse=True)
            beams = next_beams[: self.beam_width]

        best = beams[0]
        all_actions = tuple(pre_actions) + best.actions

        # Build Stockfish PV DecisionTrace comparing Top-3 joint tactical lines!
        if best.actions:
            pv_cands: list[CandidateEval] = []
            for b in beams[:3]:
                if not b.actions:
                    continue
                pv_cands.append(
                    CandidateEval(
                        action=b.actions[0],
                        score=round(b.score, 2),
                        components={
                            "damage_dealt": round(b.damage_dealt, 1),
                            "counter_damage": round(b.counter_damage, 1),
                            "kills_score": round(b.kills_score, 1),
                            "death_risk": round(-b.death_risk_penalty, 1),
                        },
                        rationale=(
                            f"합동 전술 수순({len(b.actions)}개 명령): "
                            f"예상 가해 {b.damage_dealt:.0f} / 반격피해 {b.counter_damage:.0f} / "
                            f"격파점수 {b.kills_score:.0f}"
                        ),
                    )
                )
            if pv_cands:
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="TACTICS_BEAM",
                        subject=f"전술 교전 ({len(engaged_units)}기 협동)",
                        chosen=pv_cands[0],
                        alternatives=tuple(pv_cands[1:]),
                    )
                )

        return TacticalPlanResult(
            actions=all_actions,
            handled_unit_ids=frozenset(u.unit_id for u in engaged_units),
            decision_traces=tuple(traces),
            expected_kills=round(best.kills_score / 120.0, 2),
            expected_damage_dealt=round(best.damage_dealt, 1),
            expected_counter_damage=round(best.counter_damage, 1),
        )

    def _expand_unit_in_beam(
        self,
        unit: UnitState,
        beam: _BeamState,
        state: GameState,
    ) -> list[_BeamState]:
        """Generate top candidate actions for `unit` inside `beam` and return scored next beams."""
        alive_enemies = tuple(e for e in beam.enemies if e.hp > 0)
        occupied_friendly = {
            u.coord
            for u in beam.friendly
            if u.unit_id != unit.unit_id and u.hp > 0 and u.is_civilian == unit.is_civilian
        }
        occupied_enemy = {e.coord for e in alive_enemies if not e.is_civilian}
        blocked = occupied_friendly | occupied_enemy

        sim_state = state.model_copy(
            update={"my_units": beam.friendly, "visible_enemy_units": alive_enemies}
        )
        reach = reachable_hexes(unit, sim_state, occupied=blocked)
        candidates: list[_BeamState] = []

        # --- Case A: Civilian unit (retreat to safest hex or skip) ---
        if unit.is_civilian:
            for dest in reach:
                u_after = unit.model_copy(update={"coord": dest, "moves_remaining": 0.0})
                acts = (
                    (*beam.actions, UnitMoveAction(unit_id=unit.unit_id, target=dest))
                    if dest != unit.coord
                    else (*beam.actions, UnitSkipAction(unit_id=unit.unit_id))
                )
                cand = self._finalize_candidate(
                    beam,
                    friendly=_replace_unit(beam.friendly, u_after),
                    enemies=beam.enemies,
                    actions=acts,
                    state=state,
                )
                candidates.append(cand)
            candidates.sort(key=lambda c: c.score, reverse=True)
            return candidates[: self.max_candidates_per_unit]

        # --- Case B: Ranged unit (shoot in place, OR kite/move 1 flat tile + shoot, OR retreat/heal) ---
        if is_ranged_unit(unit):
            rng = unit_attack_range(unit)
            for pos, rem_after_move in reach.items():
                # Can shoot from `pos` if staying put OR still have movement left after moving!
                can_shoot_here = (pos == unit.coord) or (rem_after_move > 0.0)
                if can_shoot_here:
                    for enemy in alive_enemies:
                        if enemy.is_civilian:
                            continue
                        d = hex_distance(pos, enemy.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                        if d <= rng and has_ranged_line_of_sight(
                            pos,
                            enemy.coord,
                            state.tiles,
                            map_width=state.map_width,
                            map_height=state.map_height,
                            wrap_x=state.wrap_x,
                        ):
                            prev = preview_combat(
                                unit,
                                enemy,
                                attacker_pos=pos,
                                all_friendly=beam.friendly,
                                all_enemies=alive_enemies,
                                tiles=state.tiles,
                                map_width=state.map_width,
                                wrap_x=state.wrap_x,
                                defender_is_deity_ai=self.defender_is_deity_ai,
                                is_ranged=True,
                            )
                            dmg_val = prev.damage_to_defender.expected_damage
                            new_e_hp = max(0, round(enemy.hp - dmg_val))
                            kill_pts = (
                                120.0 * prev.kill_probability
                                + (
                                    _city_defense_priority(
                                        enemy,
                                        state.my_cities,
                                        map_width=state.map_width,
                                        wrap_x=state.wrap_x,
                                    )
                                    if prev.kill_probability >= 0.5
                                    else 0.0
                                )
                            )
                            u_after = unit.model_copy(
                                update={"coord": pos, "moves_remaining": 0.0, "has_attacked": True}
                            )
                            e_after = enemy.model_copy(update={"hp": new_e_hp})
                            seq: list[Action] = list(beam.actions)
                            if pos != unit.coord:
                                seq.append(UnitMoveAction(unit_id=unit.unit_id, target=pos))
                            seq.append(
                                UnitRangedAttackAction(unit_id=unit.unit_id, target=enemy.coord)
                            )
                            candidates.append(
                                self._finalize_candidate(
                                    beam,
                                    friendly=_replace_unit(beam.friendly, u_after),
                                    enemies=_replace_unit(beam.enemies, e_after),
                                    actions=tuple(seq),
                                    state=state,
                                    add_dmg=dmg_val,
                                    add_kills=kill_pts,
                                )
                            )

                # Pure reposition / kite away / heal
                if pos != unit.coord:
                    u_after = unit.model_copy(update={"coord": pos, "moves_remaining": 0.0})
                    candidates.append(
                        self._finalize_candidate(
                            beam,
                            friendly=_replace_unit(beam.friendly, u_after),
                            enemies=beam.enemies,
                            actions=(*beam.actions, UnitMoveAction(unit_id=unit.unit_id, target=pos)),
                            state=state,
                        )
                    )

            # Heal / Fortify in place option
            candidates.append(self._make_defend_candidate(unit, beam, state))
            candidates.sort(key=lambda c: c.score, reverse=True)
            return candidates[: self.max_candidates_per_unit]

        # --- Case C: Melee / Cavalry / Recon combat unit ---
        # 1. Melee attacks against any enemy adjacent to a reachable hex (with remaining moves)
        for enemy in alive_enemies:
            # Find best reachable staging hex adjacent to `enemy`
            adj_hexes = [
                (pos, rem)
                for pos, rem in reach.items()
                if hex_distance(pos, enemy.coord, map_width=state.map_width, wrap_x=state.wrap_x) == 1
                and (pos == unit.coord or rem > 0.0)
            ]
            if not adj_hexes:
                continue

            # Pick the staging hex with best defensive terrain & non-river crossing
            adj_hexes.sort(
                key=lambda item: (
                    0 if item[0] == unit.coord else -1,
                    tile_defense_bonus(t) if (t := state.tile_at(item[0])) is not None else 0,
                ),
                reverse=True,
            )
            stage_pos, _ = adj_hexes[0]

            if enemy.is_civilian:
                # Capture enemy Settler / Builder — zero counter-damage, huge macro swing!
                u_after = unit.model_copy(
                    update={"coord": enemy.coord, "moves_remaining": 0.0, "has_attacked": True}
                )
                e_after = enemy.model_copy(update={"hp": 0})
                seq = list(beam.actions)
                if stage_pos != unit.coord:
                    seq.append(UnitMoveAction(unit_id=unit.unit_id, target=stage_pos))
                seq.append(UnitAttackAction(unit_id=unit.unit_id, target=enemy.coord))
                candidates.append(
                    self._finalize_candidate(
                        beam,
                        friendly=_replace_unit(beam.friendly, u_after),
                        enemies=_replace_unit(beam.enemies, e_after),
                        actions=tuple(seq),
                        state=state,
                        add_kills=160.0,
                    )
                )
                continue

            prev = preview_combat(
                unit,
                enemy,
                attacker_pos=stage_pos,
                all_friendly=beam.friendly,
                all_enemies=alive_enemies,
                tiles=state.tiles,
                map_width=state.map_width,
                wrap_x=state.wrap_x,
                defender_is_deity_ai=self.defender_is_deity_ai,
                is_ranged=False,
            )
            dmg_def = prev.damage_to_defender.expected_damage
            dmg_att = prev.damage_to_attacker.expected_damage
            new_e_hp = max(0, round(enemy.hp - dmg_def))
            new_u_hp = max(0, round(unit.hp - dmg_att))
            # If melee unit kills defender, it advances onto defender's hex!
            final_pos = enemy.coord if new_e_hp == 0 else stage_pos
            u_after = unit.model_copy(
                update={
                    "coord": final_pos,
                    "hp": new_u_hp,
                    "moves_remaining": 0.0,
                    "has_attacked": True,
                }
            )
            e_after = enemy.model_copy(update={"hp": new_e_hp})
            kill_pts = (
                120.0 * prev.kill_probability
                + (
                    _city_defense_priority(
                        enemy, state.my_cities, map_width=state.map_width, wrap_x=state.wrap_x
                    )
                    if prev.kill_probability >= 0.5
                    else 0.0
                )
            )
            death_pen = 160.0 * prev.attacker_death_probability
            seq = list(beam.actions)
            if stage_pos != unit.coord:
                seq.append(UnitMoveAction(unit_id=unit.unit_id, target=stage_pos))
            seq.append(UnitAttackAction(unit_id=unit.unit_id, target=enemy.coord))
            candidates.append(
                self._finalize_candidate(
                    beam,
                    friendly=_replace_unit(beam.friendly, u_after),
                    enemies=_replace_unit(beam.enemies, e_after),
                    actions=tuple(seq),
                    state=state,
                    add_dmg=dmg_def,
                    add_counter=dmg_att,
                    add_kills=kill_pts,
                    add_death_pen=death_pen,
                )
            )

        # 2. Tactical movement (take defensive hills/forests, block chokepoints, retreat if wounded)
        for dest in reach:
            if dest == unit.coord:
                continue
            u_after = unit.model_copy(update={"coord": dest, "moves_remaining": 0.0})
            candidates.append(
                self._finalize_candidate(
                    beam,
                    friendly=_replace_unit(beam.friendly, u_after),
                    enemies=beam.enemies,
                    actions=(*beam.actions, UnitMoveAction(unit_id=unit.unit_id, target=dest)),
                    state=state,
                )
            )

        # 3. Fortify / Heal in place
        candidates.append(self._make_defend_candidate(unit, beam, state))
        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates[: self.max_candidates_per_unit]

    def _make_defend_candidate(
        self,
        unit: UnitState,
        beam: _BeamState,
        state: GameState,
    ) -> _BeamState:
        if unit.hp < 85:
            # Healing restores +10..+15 HP in friendly/neutral territory
            healed_hp = min(unit.max_hp, unit.hp + 12)
            u_after = unit.model_copy(
                update={
                    "hp": healed_hp,
                    "moves_remaining": 0.0,
                    "fortified_turns": min(2, unit.fortified_turns + 1),
                }
            )
            act: Action = UnitHealAction(unit_id=unit.unit_id)
        else:
            u_after = unit.model_copy(
                update={
                    "moves_remaining": 0.0,
                    "fortified_turns": min(2, unit.fortified_turns + 1),
                }
            )
            act = UnitFortifyAction(unit_id=unit.unit_id)
        return self._finalize_candidate(
            beam,
            friendly=_replace_unit(beam.friendly, u_after),
            enemies=beam.enemies,
            actions=(*beam.actions, act),
            state=state,
        )

    def _finalize_candidate(
        self,
        parent: _BeamState,
        *,
        friendly: tuple[UnitState, ...],
        enemies: tuple[UnitState, ...],
        actions: tuple[Action, ...],
        state: GameState,
        add_dmg: float = 0.0,
        add_counter: float = 0.0,
        add_kills: float = 0.0,
        add_death_pen: float = 0.0,
    ) -> _BeamState:
        draft = _BeamState(
            friendly=friendly,
            enemies=enemies,
            actions=actions,
            damage_dealt=parent.damage_dealt + add_dmg,
            counter_damage=parent.counter_damage + add_counter,
            kills_score=parent.kills_score + add_kills,
            death_risk_penalty=parent.death_risk_penalty + add_death_pen,
            score=0.0,
        )
        sc = _score_beam_state(draft, state)
        return _BeamState(
            friendly=draft.friendly,
            enemies=draft.enemies,
            actions=draft.actions,
            damage_dealt=draft.damage_dealt,
            counter_damage=draft.counter_damage,
            kills_score=draft.kills_score,
            death_risk_penalty=draft.death_risk_penalty,
            score=sc,
        )
