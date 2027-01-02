"""1-Second Offline Live-Keyframe Replay Benchmark (`vic6 replay-bench`).

Replays `CivFishPlanner` offline across:
1. Real live Civ 6 `GameState` keyframes captured during `vic6 play` (`runs/*/keyframes.jsonl`), and
2. Built-in real-game regression scenarios covering Gold Spending, Anti-Barbarian Civilian Flee,
   Early Defense Readiness, Expansion Tempo, and Fog-Frontier Scouting / Open Borders.

Because every keyframe is evaluated strictly in-memory without launching Civ 6, strategy and
tactics changes can be benchmarked in <1 second with zero simulation drift on real live maps.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from vic6.domain.actions import (
    Action,
    CityPurchaseAction,
    CityPurchaseTileAction,
    CityRangedAttackAction,
    CitySetProductionAction,
    ProposeDealAction,
    SendDelegationAction,
    UnitAttackAction,
    UnitFoundCityAction,
    UnitMoveAction,
    UnitRangedAttackAction,
    UnitUpgradeAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameModesConfig,
    GameState,
    PlayerPublicState,
    TileState,
    TileVisibility,
    UnitState,
)
from vic6.engine.civfish_planner import CivFishPlanner
from vic6.engine.mvp_runner import TurnPlanner
from vic6.eval.evaluator import PositionEvaluator
from vic6.eval.local_winprob import LocalMLPositionEvaluator
from vic6.eval.telemetry import load_keyframes_jsonl
from vic6.rules.civ_profiles import resolve_civ_profile


@dataclass(frozen=True, slots=True)
class ReplayScenario:
    """One offline replay evaluation case (either live-captured keyframe or built-in scenario)."""

    scenario_id: str
    source: str  # "LIVE_KEYFRAME" | "BUILTIN"
    reason: str
    state: GameState


@dataclass(frozen=True, slots=True)
class KpiCheckResult:
    """Per-KPI applicability and pass result on a single scenario."""

    name: str
    applicable: bool
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class ScenarioReplayResult:
    """Planner execution outcome & KPI scores for one scenario."""

    scenario_id: str
    source: str
    turn: int
    civ_type: str
    win_probability: float
    actions_count: int
    action_kinds: tuple[str, ...]
    duration_ms: float
    checks: tuple[KpiCheckResult, ...]


@dataclass(frozen=True, slots=True)
class ReplayBenchmarkSummary:
    """Aggregate scorecard across all evaluated live keyframes and built-in scenarios."""

    total_scenarios: int
    live_keyframes: int
    builtin_scenarios: int
    total_duration_ms: float
    avg_turn_ms: float
    overall_score_pct: float
    kpi_rates: dict[str, tuple[int, int]]  # kpi_name -> (passed, applicable)
    results: tuple[ScenarioReplayResult, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "total_scenarios": self.total_scenarios,
            "live_keyframes": self.live_keyframes,
            "builtin_scenarios": self.builtin_scenarios,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "avg_turn_ms": round(self.avg_turn_ms, 2),
            "overall_score_pct": round(self.overall_score_pct, 2),
            "kpi_rates": {
                k: {
                    "passed": p,
                    "applicable": a,
                    "rate_pct": round((p / a) * 100.0, 1) if a > 0 else 100.0,
                }
                for k, (p, a) in self.kpi_rates.items()
            },
            "scenarios": [
                {
                    "scenario_id": r.scenario_id,
                    "source": r.source,
                    "turn": r.turn,
                    "civ_type": r.civ_type,
                    "win_probability": round(r.win_probability, 4),
                    "actions_count": r.actions_count,
                    "action_kinds": list(r.action_kinds),
                    "duration_ms": round(r.duration_ms, 2),
                    "checks": [
                        {
                            "name": c.name,
                            "applicable": c.applicable,
                            "passed": c.passed,
                            "detail": c.detail,
                        }
                        for c in r.checks
                    ],
                }
                for r in self.results
            ],
        }


def _make_patch_tiles(
    cx: int,
    cy: int,
    radius: int,
    *,
    owner_center: int | None = None,
    resource_at: dict[tuple[int, int], str] | None = None,
) -> dict[tuple[int, int], TileState]:
    tiles: dict[tuple[int, int], TileState] = {}
    res_map = resource_at or {}
    for y in range(max(0, cy - radius), cy + radius + 1):
        for x in range(max(0, cx - radius), cx + radius + 1):
            dist = hex_distance(HexCoord(x=cx, y=cy), HexCoord(x=x, y=y), map_width=44, wrap_x=True)
            if dist > radius:
                continue
            vis = TileVisibility.VISIBLE if dist <= max(2, radius - 1) else TileVisibility.REVEALED
            owner = owner_center if (owner_center is not None and dist <= 1) else None
            tiles[(x, y)] = TileState(
                coord=HexCoord(x=x, y=y),
                visibility=vis,
                terrain="TERRAIN_PLAINS" if (x + y) % 2 == 0 else "TERRAIN_GRASS",
                is_hills=((x + y) % 3 == 0),
                is_fresh_water=(dist <= 1),
                is_river_adjacent=(dist == 1),
                resource=res_map.get((x, y)),
                owner_id=owner,
            )
    return tiles


def build_builtin_replay_scenarios() -> list[ReplayScenario]:
    """Curated built-in live-like stress scenarios covering core Deity strategy KPIs."""
    scenarios: list[ReplayScenario] = []

    # 1. T1 Opening Settle + Scout/Warrior exploration
    t1_tiles = _make_patch_tiles(10, 10, 3, resource_at={(11, 10): "RESOURCE_WHEAT"})
    scenarios.append(
        ReplayScenario(
            scenario_id="builtin_t1_opening",
            source="BUILTIN",
            reason="CHECKPOINT",
            state=GameState(
                turn=1,
                game_speed="GAMESPEED_ONLINE",
                map_width=44,
                map_height=26,
                modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_ROME",
                    leader_type="LEADER_TRAJAN",
                    treasury_gold=20.0,
                    science_per_turn=2.0,
                    culture_per_turn=1.5,
                ),
                my_cities=(),
                my_units=(
                    UnitState(
                        unit_id=1,
                        owner_id=0,
                        unit_type="UNIT_SETTLER",
                        coord=HexCoord(x=10, y=10),
                        moves_remaining=2.0,
                        max_moves=2.0,
                        is_civilian=True,
                    ),
                    UnitState(
                        unit_id=2,
                        owner_id=0,
                        unit_type="UNIT_WARRIOR",
                        coord=HexCoord(x=11, y=10),
                        combat_strength=20,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                ),
                tiles=t1_tiles,
            ),
        )
    )

    # 2. T28 Anti-Barbarian Civilian Flee & Active Defense
    t28_tiles = _make_patch_tiles(12, 12, 4, owner_center=0)
    scenarios.append(
        ReplayScenario(
            scenario_id="builtin_t28_barb_civilian_flee",
            source="BUILTIN",
            reason="BLUNDER",
            state=GameState(
                turn=28,
                game_speed="GAMESPEED_ONLINE",
                map_width=44,
                map_height=26,
                modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_GREECE",
                    leader_type="LEADER_PERICLES",
                    treasury_gold=340.0,
                    gold_per_turn=14.0,
                    science_per_turn=10.0,
                    culture_per_turn=8.0,
                ),
                my_cities=(
                    CityState(
                        city_id=100,
                        owner_id=0,
                        name="Athens",
                        coord=HexCoord(x=12, y=12),
                        is_capital=True,
                        population=4,
                        current_production=None,
                    ),
                ),
                my_units=(
                    UnitState(
                        unit_id=10,
                        owner_id=0,
                        unit_type="UNIT_BUILDER",
                        coord=HexCoord(x=13, y=12),
                        moves_remaining=2.0,
                        max_moves=2.0,
                        build_charges=3,
                        is_civilian=True,
                    ),
                    UnitState(
                        unit_id=11,
                        owner_id=0,
                        unit_type="UNIT_ARCHER",
                        coord=HexCoord(x=12, y=13),
                        combat_strength=15,
                        ranged_strength=25,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                ),
                visible_enemy_units=(
                    UnitState(
                        unit_id=901,
                        owner_id=63,
                        unit_type="UNIT_WARRIOR",
                        coord=HexCoord(x=14, y=12),
                        combat_strength=20,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                ),
                tiles=t28_tiles,
            ),
        )
    )

    # 3. T45 Unspent 650 Gold Treasury -> Active Gold Spending + Expansion
    t45_tiles = _make_patch_tiles(
        15,
        12,
        5,
        owner_center=0,
        resource_at={(16, 12): "RESOURCE_GOLD", (14, 12): "RESOURCE_IRON"},
    )
    scenarios.append(
        ReplayScenario(
            scenario_id="builtin_t45_gold_spending",
            source="BUILTIN",
            reason="CHECKPOINT",
            state=GameState(
                turn=45,
                game_speed="GAMESPEED_ONLINE",
                map_width=44,
                map_height=26,
                modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_KOREA",
                    leader_type="LEADER_SEONDEOK",
                    treasury_gold=680.0,
                    gold_per_turn=28.0,
                    science_per_turn=24.0,
                    culture_per_turn=14.0,
                    trade_routes_used=0,
                    trade_routes_cap=1,
                ),
                my_cities=(
                    CityState(
                        city_id=200,
                        owner_id=0,
                        name="Gyeongju",
                        coord=HexCoord(x=15, y=12),
                        is_capital=True,
                        population=6,
                        current_production="BUILDING_LIBRARY",
                    ),
                    CityState(
                        city_id=201,
                        owner_id=0,
                        name="Busan",
                        coord=HexCoord(x=19, y=12),
                        is_capital=False,
                        population=3,
                        current_production=None,
                    ),
                ),
                my_units=(
                    UnitState(
                        unit_id=20,
                        owner_id=0,
                        unit_type="UNIT_SLINGER",
                        coord=HexCoord(x=15, y=13),
                        combat_strength=5,
                        ranged_strength=15,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                    UnitState(
                        unit_id=21,
                        owner_id=0,
                        unit_type="UNIT_SCOUT",
                        coord=HexCoord(x=18, y=14),
                        combat_strength=10,
                        moves_remaining=3.0,
                        max_moves=3.0,
                    ),
                ),
                players=(
                    PlayerPublicState(
                        player_id=1,
                        civ_type="CIVILIZATION_EGYPT",
                        leader_type="LEADER_CLEOPATRA",
                        is_met=True,
                        military_strength=95,
                        science_per_turn=26.0,
                        cities_count=4,
                        delegation_sent=True,
                        open_borders_to_us=False,
                    ),
                ),
                tiles=t45_tiles,
            ),
        )
    )

    # 4. T50 Narrow Scouting & Open Borders Diplomacy
    t50_tiles = _make_patch_tiles(20, 14, 4, owner_center=0)
    scenarios.append(
        ReplayScenario(
            scenario_id="builtin_t50_scout_open_borders",
            source="BUILTIN",
            reason="CHECKPOINT",
            state=GameState(
                turn=50,
                game_speed="GAMESPEED_ONLINE",
                map_width=44,
                map_height=26,
                modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_GERMANY",
                    leader_type="LEADER_BARBAROSSA",
                    treasury_gold=260.0,
                    gold_per_turn=22.0,
                    science_per_turn=30.0,
                    culture_per_turn=18.0,
                ),
                my_cities=(
                    CityState(
                        city_id=300,
                        owner_id=0,
                        name="Aachen",
                        coord=HexCoord(x=20, y=14),
                        is_capital=True,
                        population=6,
                        current_production="BUILDING_GRANARY",
                    ),
                ),
                my_units=(
                    UnitState(
                        unit_id=30,
                        owner_id=0,
                        unit_type="UNIT_SCOUT",
                        coord=HexCoord(x=22, y=14),
                        combat_strength=10,
                        moves_remaining=3.0,
                        max_moves=3.0,
                    ),
                    UnitState(
                        unit_id=31,
                        owner_id=0,
                        unit_type="UNIT_SCOUT",
                        coord=HexCoord(x=18, y=14),
                        combat_strength=10,
                        moves_remaining=3.0,
                        max_moves=3.0,
                    ),
                ),
                players=(
                    PlayerPublicState(
                        player_id=2,
                        civ_type="CIVILIZATION_FRANCE",
                        leader_type="LEADER_CATHERINE_DE_MEDICI",
                        is_met=True,
                        military_strength=70,
                        science_per_turn=24.0,
                        cities_count=4,
                        delegation_sent=True,
                        open_borders_to_us=False,
                    ),
                ),
                tiles=t50_tiles,
            ),
        )
    )

    # 5. T60 Rival Invasion Pressure -> Military Defense Response
    t60_tiles = _make_patch_tiles(10, 10, 5, owner_center=0)
    scenarios.append(
        ReplayScenario(
            scenario_id="builtin_t60_defense_response",
            source="BUILTIN",
            reason="BLUNDER",
            state=GameState(
                turn=60,
                game_speed="GAMESPEED_ONLINE",
                map_width=44,
                map_height=26,
                modes=GameModesConfig(secret_societies=True, monopolies_and_corporations=True),
                empire=EmpirePrivateState(
                    player_id=0,
                    civ_type="CIVILIZATION_JAPAN",
                    leader_type="LEADER_HOJO",
                    treasury_gold=420.0,
                    gold_per_turn=25.0,
                    science_per_turn=38.0,
                    culture_per_turn=22.0,
                ),
                my_cities=(
                    CityState(
                        city_id=400,
                        owner_id=0,
                        name="Kyoto",
                        coord=HexCoord(x=10, y=10),
                        is_capital=True,
                        population=7,
                        current_production=None,
                    ),
                ),
                my_units=(
                    UnitState(
                        unit_id=40,
                        owner_id=0,
                        unit_type="UNIT_ARCHER",
                        coord=HexCoord(x=10, y=10),
                        combat_strength=15,
                        ranged_strength=25,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                    UnitState(
                        unit_id=41,
                        owner_id=0,
                        unit_type="UNIT_WARRIOR",
                        coord=HexCoord(x=11, y=10),
                        combat_strength=20,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                ),
                visible_enemy_units=(
                    UnitState(
                        unit_id=950,
                        owner_id=3,
                        unit_type="UNIT_SWORDSMAN",
                        coord=HexCoord(x=12, y=10),
                        combat_strength=35,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                    UnitState(
                        unit_id=951,
                        owner_id=3,
                        unit_type="UNIT_ARCHER",
                        coord=HexCoord(x=13, y=10),
                        combat_strength=15,
                        ranged_strength=25,
                        moves_remaining=2.0,
                        max_moves=2.0,
                    ),
                ),
                players=(
                    PlayerPublicState(
                        player_id=3,
                        civ_type="CIVILIZATION_MACEDON",
                        leader_type="LEADER_ALEXANDER",
                        is_met=True,
                        at_war=True,
                        military_strength=260,
                        science_per_turn=32.0,
                        cities_count=5,
                    ),
                ),
                tiles=t60_tiles,
            ),
        )
    )

    return scenarios


def load_live_replay_scenarios(runs_dir: Path) -> list[ReplayScenario]:
    """Load all real live `GameState` keyframes found under `runs_dir/*/keyframes.jsonl`."""
    scenarios: list[ReplayScenario] = []
    if not runs_dir.is_dir():
        return scenarios
    for kf_file in sorted(runs_dir.glob("*/keyframes.jsonl")):
        try:
            records = load_keyframes_jsonl(kf_file)
        except Exception:
            continue
        for rec in records:
            try:
                state = rec.to_game_state()
            except Exception:
                continue
            scenarios.append(
                ReplayScenario(
                    scenario_id=f"{rec.run_id}_T{rec.turn}_{rec.reason.lower()}",
                    source="LIVE_KEYFRAME",
                    reason=rec.reason,
                    state=state,
                )
            )
    return scenarios


def _evaluate_scenario_kpis(state: GameState, actions: list[Action]) -> tuple[KpiCheckResult, ...]:
    checks: list[KpiCheckResult] = []

    # 1. Gold Utilization (treasury >= 240 with cities present)
    gold_app = state.empire.treasury_gold >= 240.0 and len(state.my_cities) > 0
    gold_actions = [
        a
        for a in actions
        if isinstance(
            a,
            (
                CityPurchaseAction,
                UnitUpgradeAction,
                CityPurchaseTileAction,
                SendDelegationAction,
                ProposeDealAction,
            ),
        )
    ]
    checks.append(
        KpiCheckResult(
            name="gold_spending",
            applicable=gold_app,
            passed=(not gold_app) or bool(gold_actions),
            detail=(
                f"gold={int(state.empire.treasury_gold)}, spend_actions={len(gold_actions)}"
                if gold_app
                else "n/a"
            ),
        )
    )

    # 2. Civilian Safety (every Settler/Builder within <= 2 tiles of visible enemy flees further away)
    endangered_civs = [
        u
        for u in state.my_units
        if u.is_civilian
        and u.moves_remaining > 0
        and any(
            not e.is_civilian
            and hex_distance(u.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 2
            for e in state.visible_enemy_units
        )
    ]
    civ_app = bool(endangered_civs)
    civ_ok = True
    civ_detail = "n/a"
    if civ_app:
        move_by_uid = {
            a.unit_id: a.target for a in actions if isinstance(a, UnitMoveAction)
        }
        founded_uids = {a.unit_id for a in actions if isinstance(a, UnitFoundCityAction)}
        safe_cnt = 0
        for u in endangered_civs:
            if u.unit_id in founded_uids:
                safe_cnt += 1
                continue
            dst = move_by_uid.get(u.unit_id)
            if dst is None:
                civ_ok = False
                continue
            cur_min = min(
                hex_distance(u.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for e in state.visible_enemy_units
                if not e.is_civilian
            )
            new_min = min(
                hex_distance(dst, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for e in state.visible_enemy_units
                if not e.is_civilian
            )
            if new_min > cur_min:
                safe_cnt += 1
            else:
                civ_ok = False
        civ_detail = f"fled={safe_cnt}/{len(endangered_civs)}"
    checks.append(
        KpiCheckResult(
            name="civilian_safety",
            applicable=civ_app,
            passed=civ_ok,
            detail=civ_detail,
        )
    )

    # 3. Defense Readiness (enemy <= 5 tiles of a city or at war with inferior military)
    city_under_threat = any(
        hex_distance(c.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 5
        for c in state.my_cities
        for e in state.visible_enemy_units
        if not e.is_civilian
    )
    war_outgunned = any(
        r.at_war and r.military_strength > max(40, state.my_military_strength * 1.4)
        for r in state.met_major_rivals
    )
    def_app = city_under_threat or war_outgunned
    def_actions = [
        a
        for a in actions
        if isinstance(
            a, (UnitAttackAction, UnitRangedAttackAction, CityRangedAttackAction, UnitUpgradeAction)
        )
        or (
            isinstance(a, (CityPurchaseAction, CitySetProductionAction))
            and (
                a.item_type == "BUILDING_WALLS"
                or a.item_type
                in {
                    "UNIT_SLINGER",
                    "UNIT_ARCHER",
                    "UNIT_WARRIOR",
                    "UNIT_SPEARMAN",
                    "UNIT_SWORDSMAN",
                    "UNIT_CROSSBOWMAN",
                    "UNIT_HORSEMAN",
                    "UNIT_KNIGHT",
                }
            )
        )
    ]
    checks.append(
        KpiCheckResult(
            name="defense_readiness",
            applicable=def_app,
            passed=(not def_app) or bool(def_actions),
            detail=f"defense_actions={len(def_actions)}" if def_app else "n/a",
        )
    )

    # 4. Expansion Tempo (ready Settler acts, or < 4 cities with idle city/gold takes expansion action)
    ready_settlers = [
        u for u in state.my_units if u.unit_type == "UNIT_SETTLER" and u.moves_remaining > 0
    ]
    exp_app = bool(ready_settlers)
    exp_ok = True
    if exp_app:
        acted_uids = {
            a.unit_id
            for a in actions
            if isinstance(a, (UnitFoundCityAction, UnitMoveAction))
        }
        exp_ok = any(u.unit_id in acted_uids for u in ready_settlers)
    checks.append(
        KpiCheckResult(
            name="expansion_tempo",
            applicable=exp_app,
            passed=exp_ok,
            detail=f"settlers={len(ready_settlers)}, acted={exp_ok}" if exp_app else "n/a",
        )
    )

    # 5. Frontier Scouting & Open Borders
    ready_scouts = [
        u
        for u in state.my_units
        if u.unit_type in {"UNIT_SCOUT", "UNIT_SKIRMISHER", "UNIT_RANGER"} and u.moves_remaining > 0
    ]
    need_ob = any(
        not r.at_war and not r.open_borders_to_us and state.empire.treasury_gold >= 40.0
        for r in state.met_major_rivals
    )
    scout_app = bool(ready_scouts) or need_ob
    scout_moved = any(
        isinstance(a, UnitMoveAction) and any(u.unit_id == a.unit_id for u in ready_scouts)
        for a in actions
    )
    ob_proposed = any(
        isinstance(a, ProposeDealAction) and any("OPEN_BORDERS" in it for it in a.request_items)
        for a in actions
    )
    scout_ok = (not ready_scouts or scout_moved) and (
        (not need_ob) or ob_proposed or scout_moved
    )
    checks.append(
        KpiCheckResult(
            name="frontier_scouting",
            applicable=scout_app,
            passed=(not scout_app) or scout_ok,
            detail=(
                f"scout_moved={scout_moved}, open_borders_deal={ob_proposed}"
                if scout_app
                else "n/a"
            ),
        )
    )

    return tuple(checks)


def run_replay_benchmark(
    *,
    runs_dir: Path = Path("runs"),
    include_builtin: bool = True,
    planner: TurnPlanner | None = None,
    evaluator: PositionEvaluator | None = None,
) -> ReplayBenchmarkSummary:
    """Replay `CivFishPlanner` offline across all live keyframes (+ built-in scenarios) in <1s."""
    live = load_live_replay_scenarios(runs_dir)
    builtins = build_builtin_replay_scenarios() if include_builtin else []
    scenarios = [*live, *builtins]

    active_planner: TurnPlanner = planner if planner is not None else CivFishPlanner()
    active_eval: PositionEvaluator = (
        evaluator if evaluator is not None else LocalMLPositionEvaluator()
    )

    t_all_start = time.perf_counter()
    results: list[ScenarioReplayResult] = []
    kpi_totals: dict[str, list[int]] = {
        "gold_spending": [0, 0],
        "civilian_safety": [0, 0],
        "defense_readiness": [0, 0],
        "expansion_tempo": [0, 0],
        "frontier_scouting": [0, 0],
    }

    for sc in scenarios:
        profile = resolve_civ_profile(sc.state.empire.civ_type, sc.state.empire.leader_type)
        t0 = time.perf_counter()
        ev = active_eval.evaluate(sc.state, profile)
        actions = active_planner.plan_turn(sc.state, profile)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        checks = _evaluate_scenario_kpis(sc.state, actions)
        for c in checks:
            if c.applicable:
                bucket = kpi_totals.setdefault(c.name, [0, 0])
                bucket[1] += 1
                if c.passed:
                    bucket[0] += 1
        results.append(
            ScenarioReplayResult(
                scenario_id=sc.scenario_id,
                source=sc.source,
                turn=sc.state.turn,
                civ_type=sc.state.empire.civ_type,
                win_probability=ev.win_probability,
                actions_count=len(actions),
                action_kinds=tuple(a.kind for a in actions),
                duration_ms=dt_ms,
                checks=checks,
            )
        )

    total_ms = (time.perf_counter() - t_all_start) * 1000.0
    total_passed = sum(v[0] for v in kpi_totals.values())
    total_applicable = sum(v[1] for v in kpi_totals.values())
    overall_pct = (total_passed / total_applicable * 100.0) if total_applicable > 0 else 100.0

    return ReplayBenchmarkSummary(
        total_scenarios=len(scenarios),
        live_keyframes=len(live),
        builtin_scenarios=len(builtins),
        total_duration_ms=total_ms,
        avg_turn_ms=(total_ms / len(scenarios)) if scenarios else 0.0,
        overall_score_pct=overall_pct,
        kpi_rates={k: (v[0], v[1]) for k, v in kpi_totals.items()},
        results=tuple(results),
    )


def save_replay_report(summary: ReplayBenchmarkSummary, out_path: Path) -> Path:
    """Write replay benchmark JSON report for before/after strategy comparisons."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(summary.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return out_path
