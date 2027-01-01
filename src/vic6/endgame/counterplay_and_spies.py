"""Rival Victory Counter-Interdiction & Automated Espionage (Spy) Manager.

Prevents late-game surprise Deity defeats across ALL 4 rival victory conditions:
1. Anti-Science: Dispatches Spies on `SPY_DISRUPT_ROCKETRY` to pillage rival Spaceports
   and builds Spies proactively once Diplomatic Service is unlocked.
2. Anti-Culture / Monopolies Surge: Blocks Open Borders to Culture threats, prioritizes
   `SPY_STEAL_GREAT_WORK`, and boosts domestic Culture defense.
3. Anti-Religion: Emergency Faith-purchase of Inquisitor/Apostle (or condemnation alert)
   when a rival converts N-2 civilizations.
4. Anti-Diplomacy: Identifies World Congress `-2 DVP` target and cuts Diplomatic Favor sales.
5. Defensive Counterspy: Protects our primary Spaceport / Commercial Hub / IZ cluster
   so AI Spies never sabotage our own Exoplanet launch!
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.actions import (
    Action,
    AssignSpyMissionAction,
    CityPurchaseAction,
    CitySetProductionAction,
)
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import GameState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import RivalThreatEstimate, estimate_rival_threats


@dataclass(frozen=True, slots=True)
class CounterplayPlan:
    threats: tuple[RivalThreatEstimate, ...]
    block_open_borders_player_ids: frozenset[int]
    world_congress_downvote_player_id: int | None
    actions: tuple[Action, ...]
    traces: tuple[DecisionTrace, ...]
    handled_city_ids: frozenset[int]
    handled_unit_ids: frozenset[int]


def _find_rival_district_coord(
    state: GameState,
    rival_player_id: int,
    preferred_districts: tuple[str, ...],
) -> HexCoord | None:
    """Locate a revealed target tile (preferring specific districts, falling back to rival city)."""
    for d_type in preferred_districts:
        for tile in state.tiles.values():
            if tile.owner_id == rival_player_id and tile.district == d_type:
                return tile.coord
    rival_cities = [c for c in state.revealed_foreign_cities if c.owner_id == rival_player_id]
    if rival_cities:
        cap = next((c for c in rival_cities if c.is_capital), rival_cities[0])
        return cap.coord
    return None


def _find_my_counterspy_hub(state: GameState) -> HexCoord | None:
    """Find our highest-value hex to guard with a Defensive Counterspy (Spaceport > Commercial Hub > Capital)."""
    for d_type in ("DISTRICT_SPACEPORT", "DISTRICT_COMMERCIAL_HUB", "DISTRICT_INDUSTRIAL_ZONE"):
        for tile in state.tiles.values():
            if tile.owner_id == state.empire.player_id and tile.district == d_type:
                return tile.coord
    if state.my_cities:
        return state.my_cities[0].coord
    return None


def plan_rival_counterplay_and_spies(
    state: GameState,
    profile: CivProfile,
    *,
    already_handled_units: frozenset[int] = frozenset(),
    assigned_city_ids: frozenset[int] = frozenset(),
) -> CounterplayPlan:
    """Evaluate all rival victory threats and coordinate defensive/offensive Spies & counter-actions."""
    del profile
    threats = tuple(estimate_rival_threats(state))
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    handled_cities: set[int] = set()
    handled_units: set[int] = set()
    block_ob_ids: set[int] = set()
    wc_downvote_pid: int | None = None

    sci_threat: RivalThreatEstimate | None = None
    cul_threat: RivalThreatEstimate | None = None
    rel_threat: RivalThreatEstimate | None = None

    for th in threats:
        if th.victory_type == "SCIENCE" and th.estimated_turns_to_win <= 85.0:
            if sci_threat is None or th.estimated_turns_to_win < sci_threat.estimated_turns_to_win:
                sci_threat = th
        elif th.victory_type == "CULTURE" and th.estimated_turns_to_win <= 50.0:
            block_ob_ids.add(th.player_id)
            if cul_threat is None or th.estimated_turns_to_win < cul_threat.estimated_turns_to_win:
                cul_threat = th
        elif th.victory_type == "RELIGION" and th.estimated_turns_to_win <= 30.0:
            if rel_threat is None or th.estimated_turns_to_win < rel_threat.estimated_turns_to_win:
                rel_threat = th
        elif (
            th.victory_type == "DIPLOMACY"
            and th.estimated_turns_to_win <= 35.0
            and wc_downvote_pid is None
        ):
            wc_downvote_pid = th.player_id

    # Also block Open Borders for any rival with high Monopoly Tourism modifier (>= 60%)
    for r in state.met_major_rivals:
        if r.victory_progress.monopoly_tourism_modifier_pct >= 60.0:
            block_ob_ids.add(r.player_id)

    # 1. Anti-Religion Emergency: Faith-buy Apostle/Inquisitor to defend against silent Religious Loss!
    if rel_threat is not None and state.empire.faith >= 300.0:
        hs_city = next(
            (c for c in state.my_cities if "DISTRICT_HOLY_SITE" in c.districts or "DISTRICT_LAVRA" in c.districts),
            None,
        )
        if hs_city is not None:
            rel_act = CityPurchaseAction(
                city_id=hs_city.city_id,
                currency="YIELD_FAITH",
                item_kind="UNIT",
                item_type="UNIT_APOSTLE",
            )
            actions.append(rel_act)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="RIVAL_COUNTERPLAY",
                    subject=f"Anti-Religion Defense vs {rel_threat.leader_type}",
                    chosen=CandidateEval(
                        action=rel_act,
                        score=295.0,
                        components={"rival_ttw": rel_threat.estimated_turns_to_win},
                        rationale=(
                            f"종교 패배 긴급 차단 ({rel_threat.leader_type} 예상 TTW {rel_threat.estimated_turns_to_win:.0f}턴): "
                            f"{hs_city.name}에서 사도 긴급 신앙 구매"
                        ),
                    ),
                )
            )

    # 2. Train Spy proactively when Diplomatic Service is unlocked and a Science/Culture threat exists (or Spaceport active)
    has_diplo_service = (
        (ds := state.empire.civics.get("CIVIC_DIPLOMATIC_SERVICE")) is not None and ds.completed
    )
    my_spies = [u for u in state.my_units if u.unit_type == "UNIT_SPY"]
    have_spaceport = any("DISTRICT_SPACEPORT" in c.districts for c in state.my_cities)
    want_spies = 2 if (sci_threat is not None or have_spaceport) else (1 if has_diplo_service else 0)
    building_spies = sum(1 for c in state.my_cities if c.current_production == "UNIT_SPY")

    if has_diplo_service and (len(my_spies) + building_spies) < want_spies:
        idle_cities = [
            c
            for c in state.my_cities
            if c.city_id not in assigned_city_ids and not c.current_production
        ]
        if idle_cities:
            spy_city = max(idle_cities, key=lambda c: c.yields.production)
            build_spy = CitySetProductionAction(
                city_id=spy_city.city_id, item_kind="UNIT", item_type="UNIT_SPY"
            )
            actions.append(build_spy)
            handled_cities.add(spy_city.city_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="ESPIONAGE",
                    subject=f"Spy Training: {spy_city.name}",
                    chosen=CandidateEval(
                        action=build_spy,
                        score=200.0,
                        components={"target_spies": float(want_spies)},
                        rationale="방첩(우주공항 방어) 및 라이벌 로켓 공학 방해용 스파이 양성",
                    ),
                )
            )

    # 3. Assign Idle Spies (Counterspy Spaceport -> Disrupt Rocketry -> Steal Great Work -> Steal Tech / Siphon Funds)
    free_spies = [
        u
        for u in my_spies
        if u.moves_remaining > 0 and u.unit_id not in already_handled_units
    ]
    counterspy_hub = _find_my_counterspy_hub(state)
    counterspy_covered = any(
        u.coord == counterspy_hub for u in my_spies if counterspy_hub is not None and u.moves_remaining <= 0
    )

    for spy in free_spies:
        # 3A. First Spy guards OUR Spaceport / core hub when we have a Spaceport!
        if have_spaceport and counterspy_hub is not None and not counterspy_covered:
            cs_act = AssignSpyMissionAction(
                unit_id=spy.unit_id,
                mission_type="SPY_COUNTERSPY",
                target_coord=counterspy_hub,
                target_player_id=state.empire.player_id,
            )
            actions.append(cs_act)
            handled_units.add(spy.unit_id)
            counterspy_covered = True
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="ESPIONAGE",
                    subject=f"Spy #{spy.unit_id} Defensive Counterspy",
                    chosen=CandidateEval(
                        action=cs_act,
                        score=270.0,
                        components={"protect_spaceport": 270.0},
                        rationale=f"아군 우주공항/핵심 구획 방첩 배치 @({counterspy_hub.x},{counterspy_hub.y}) — AI 사보타주 차단",
                    ),
                )
            )
            continue

        # 3B. Emergency Disrupt Rocketry against Science leader!
        if sci_threat is not None:
            tgt = _find_rival_district_coord(
                state,
                sci_threat.player_id,
                ("DISTRICT_SPACEPORT", "DISTRICT_INDUSTRIAL_ZONE"),
            )
            if tgt is not None:
                dr_act = AssignSpyMissionAction(
                    unit_id=spy.unit_id,
                    mission_type="SPY_DISRUPT_ROCKETRY",
                    target_coord=tgt,
                    target_player_id=sci_threat.player_id,
                )
                actions.append(dr_act)
                handled_units.add(spy.unit_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="ESPIONAGE",
                        subject=f"Spy #{spy.unit_id} -> {sci_threat.leader_type} Disrupt Rocketry",
                        chosen=CandidateEval(
                            action=dr_act,
                            score=285.0,
                            components={"rival_science_ttw": sci_threat.estimated_turns_to_win},
                            rationale=(
                                f"선두 과학 라이벌({sci_threat.leader_type}, TTW {sci_threat.estimated_turns_to_win:.0f}턴) "
                                f"우주공항 로켓 공학 방해 작전 @({tgt.x},{tgt.y})"
                            ),
                        ),
                    )
                )
                continue

        # 3C. Steal Great Work from Culture threat!
        if cul_threat is not None:
            tgt = _find_rival_district_coord(
                state, cul_threat.player_id, ("DISTRICT_THEATER",)
            )
            if tgt is not None:
                gw_act = AssignSpyMissionAction(
                    unit_id=spy.unit_id,
                    mission_type="SPY_STEAL_GREAT_WORK",
                    target_coord=tgt,
                    target_player_id=cul_threat.player_id,
                )
                actions.append(gw_act)
                handled_units.add(spy.unit_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="ESPIONAGE",
                        subject=f"Spy #{spy.unit_id} -> {cul_threat.leader_type} Steal Great Work",
                        chosen=CandidateEval(
                            action=gw_act,
                            score=230.0,
                            components={"rival_culture_ttw": cul_threat.estimated_turns_to_win},
                            rationale=f"문화 위협 라이벌({cul_threat.leader_type}) 걸작 탈취 작전 @({tgt.x},{tgt.y})",
                        ),
                    )
                )
                continue

        # 3D. Proactive Tech Boost Steal (highest Science rival) or Siphon Funds (richest rival)
        non_allies = [r for r in state.met_major_rivals if not r.is_ally]
        if non_allies:
            sci_leader = max(non_allies, key=lambda r: r.science_per_turn)
            tgt_campus = _find_rival_district_coord(
                state, sci_leader.player_id, ("DISTRICT_CAMPUS", "DISTRICT_SEOWON")
            )
            if tgt_campus is not None and sci_leader.science_per_turn >= state.empire.science_per_turn * 0.8:
                st_act = AssignSpyMissionAction(
                    unit_id=spy.unit_id,
                    mission_type="SPY_STEAL_TECH_BOOST",
                    target_coord=tgt_campus,
                    target_player_id=sci_leader.player_id,
                )
                actions.append(st_act)
                handled_units.add(spy.unit_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="ESPIONAGE",
                        subject=f"Spy #{spy.unit_id} -> {sci_leader.leader_type} Tech Boost",
                        chosen=CandidateEval(
                            action=st_act,
                            score=175.0,
                            components={"rival_spt": sci_leader.science_per_turn},
                            rationale=f"과학 선두({sci_leader.leader_type}) 기술 유레카 탈취 @({tgt_campus.x},{tgt_campus.y})",
                        ),
                    )
                )
                continue

            rich_rival = max(non_allies, key=lambda r: r.gold_per_turn)
            tgt_ch = _find_rival_district_coord(
                state, rich_rival.player_id, ("DISTRICT_COMMERCIAL_HUB",)
            )
            if tgt_ch is not None:
                sf_act = AssignSpyMissionAction(
                    unit_id=spy.unit_id,
                    mission_type="SPY_SIPHON_FUNDS",
                    target_coord=tgt_ch,
                    target_player_id=rich_rival.player_id,
                )
                actions.append(sf_act)
                handled_units.add(spy.unit_id)
                traces.append(
                    DecisionTrace(
                        turn=state.turn,
                        subsystem="ESPIONAGE",
                        subject=f"Spy #{spy.unit_id} -> {rich_rival.leader_type} Siphon Funds",
                        chosen=CandidateEval(
                            action=sf_act,
                            score=160.0,
                            components={"rival_gpt": rich_rival.gold_per_turn},
                            rationale=f"부유 라이벌({rich_rival.leader_type}) 자금 빼돌리기 @({tgt_ch.x},{tgt_ch.y})",
                        ),
                    )
                )

    return CounterplayPlan(
        threats=threats,
        block_open_borders_player_ids=frozenset(block_ob_ids),
        world_congress_downvote_player_id=wc_downvote_pid,
        actions=tuple(actions),
        traces=tuple(traces),
        handled_city_ids=frozenset(handled_cities),
        handled_unit_ids=frozenset(handled_units),
    )
