"""Marginal ROI Dynamic Production Queue, Feudalism/Magnus Chop Sync & Builder/Monopoly Router.

Evaluates every city's legal production choices by Marginal Empire-Tempo Value per Production Point,
coordinating:
- Deity Expansion Curve (T50 3-4, T100 7-9, T130 10-12 cities)
- Secret Societies synergy (Voidsingers Old God Obelisk +4 Faith & Product Slot, Owls Gilded Vault)
- Monopolies & Corporations (Currency Industry priority, Economics Corporation Product projects)
- Feudalism (+2 Builder Charges) wave synchronization & Magnus (+50%) chop routing
- Full-DLC CivProfile constraints (Kupe no bonus harvest, Brazil rainforest preserve, Vietnam woods)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from vic6.domain.actions import (
    Action,
    CitySetProductionAction,
    UnitBuildImprovementAction,
    UnitHarvestAction,
    UnitMoveAction,
)
from vic6.domain.hex_grid import HexCoord, hex_distance
from vic6.domain.state import CityState, GameState, SecretSocietyType, TileState, UnitState
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.economy.discount_and_tech import (
    city_specialty_district_slots,
    count_city_specialty_districts,
)
from vic6.economy.district_solver import plan_district_cluster
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import deity_par_targets
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES
from vic6.tactics.combat_math import tile_movement_cost


@dataclass(frozen=True, slots=True)
class BuilderTask:
    coord: HexCoord
    task_kind: str              # "REPAIR" | "INDUSTRY" | "IMPROVE" | "MAGNUS_CHOP"
    improvement_type: str | None
    priority: float
    rationale: str


def _tech_done(state: GameState, tech_type: str) -> bool:
    item = state.empire.techs.get(tech_type)
    return item is not None and item.completed


def _civic_done(state: GameState, civic_type: str) -> bool:
    item = state.empire.civics.get(civic_type)
    return item is not None and item.completed


def _feudalism_imminent(state: GameState) -> bool:
    """Return True if Feudalism (+2 Builder charges) is almost complete (70%..99%)."""
    feud = state.empire.civics.get("CIVIC_FEUDALISM")
    if feud is None or feud.completed:
        return False
    return feud.progress_ratio >= 0.70 and "POLICY_SERFDOM" not in state.empire.active_policies


def _improvement_for_tile(tile: TileState) -> str:
    """Select the canonical Civ 6 improvement for a tile's resource or terrain."""
    res = tile.resource or ""
    if res in {"RESOURCE_STONE", "RESOURCE_MARBLE", "RESOURCE_GYPSUM"}:
        return "IMPROVEMENT_QUARRY"
    if res in {"RESOURCE_IRON", "RESOURCE_COAL", "RESOURCE_ALUMINUM", "RESOURCE_URANIUM", "RESOURCE_DIAMONDS", "RESOURCE_JADE", "RESOURCE_SILVER", "RESOURCE_MERCURY", "RESOURCE_SALT", "RESOURCE_COPPER"}:
        return "IMPROVEMENT_MINE"
    if res in {"RESOURCE_HORSES", "RESOURCE_CATTLE", "RESOURCE_SHEEP"}:
        return "IMPROVEMENT_PASTURE"
    if res in {"RESOURCE_FURS", "RESOURCE_IVORY", "RESOURCE_TRUFFLES", "RESOURCE_DEER"}:
        return "IMPROVEMENT_CAMP"
    if res in {"RESOURCE_COFFEE", "RESOURCE_COCOA", "RESOURCE_COTTON", "RESOURCE_DYES", "RESOURCE_INCENSE", "RESOURCE_OLIVES", "RESOURCE_SILK", "RESOURCE_SPICES", "RESOURCE_SUGAR", "RESOURCE_TEA", "RESOURCE_TOBACCO", "RESOURCE_WINE", "RESOURCE_CITRUS", "RESOURCE_BANANAS"}:
        return "IMPROVEMENT_PLANTATION"
    if res in {"RESOURCE_AMBER", "RESOURCE_PEARLS", "RESOURCE_TURTLES", "RESOURCE_WHALES", "RESOURCE_FISH", "RESOURCE_CRABS"}:
        return "IMPROVEMENT_FISHING_BOATS"
    if tile.is_hills:
        return "IMPROVEMENT_MINE"
    if tile.feature == "FEATURE_FOREST":
        return "IMPROVEMENT_LUMBER_MILL"
    return "IMPROVEMENT_FARM"


def plan_city_production_roi(
    city: CityState,
    state: GameState,
    profile: CivProfile,
    *,
    settlers_in_flight: int = 0,
    traders_in_flight: int = 0,
) -> tuple[CitySetProductionAction | None, DecisionTrace | None]:
    """Select the highest Marginal-ROI production item for one idle city with Stockfish PV."""
    par = deity_par_targets(state.standard_turn)
    effective_cities = len(state.my_cities) + settlers_in_flight
    idle_trade_slots = max(
        0, state.empire.trade_routes_cap - state.empire.trade_routes_used - traders_in_flight
    )
    has_serfdom = "POLICY_SERFDOM" in state.empire.active_policies
    has_colonization = "POLICY_COLONIZATION" in state.empire.active_policies
    has_writing = _tech_done(state, "TECH_WRITING")
    has_currency = _tech_done(state, "TECH_CURRENCY")
    has_apprenticeship = _tech_done(state, "TECH_APPRENTICESHIP")
    has_education = _tech_done(state, "TECH_EDUCATION")
    has_banking = _tech_done(state, "TECH_BANKING")
    has_economics = _tech_done(state, "TECH_ECONOMICS")
    has_machinery = _tech_done(state, "TECH_MACHINERY")

    has_district_slot = count_city_specialty_districts(city) < city_specialty_district_slots(
        city.population
    )
    feud_wait = _feudalism_imminent(state)
    builder_count = sum(1 for u in state.my_units if u.build_charges > 0)
    unimproved_lux = sum(
        1
        for t in state.tiles.values()
        if t.owner_id == state.empire.player_id
        and t.resource in LUXURY_INDUSTRY_BONUSES
        and t.improvement is None
    )

    candidates: list[tuple[float, CitySetProductionAction, dict[str, float], str]] = []

    def _add_cand(
        item_kind: Literal["UNIT", "BUILDING", "DISTRICT", "PROJECT"],
        item_type: str,
        value: float,
        cost: float,
        comps: dict[str, float],
        rationale: str,
        target: HexCoord | None = None,
    ) -> None:
        roi = round((value / max(10.0, cost)) * 100.0, 2)
        act = CitySetProductionAction(
            city_id=city.city_id,
            item_kind=item_kind,
            item_type=item_type,
            target=target,
        )
        candidates.append((roi, act, {**comps, "eff_cost": round(cost, 1), "roi": roi}, rationale))

    # 1. Trader when trade route slots are idle (S++ especially for Owls of Minerva!)
    if idle_trade_slots > 0 and _civic_done(state, "CIVIC_FOREIGN_TRADE"):
        owls_bonus = 35.0 if state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA else 0.0
        val = 85.0 + owls_bonus
        _add_cand(
            "UNIT",
            "UNIT_TRADER",
            val,
            40.0,
            {"idle_trade_route": 85.0, "owls_envoy_synergy": owls_bonus},
            f"유휴 교역로 즉시 가동 (상인 생산, ROI 최상위{' + 미네르바 사절 시너지' if owls_bonus else ''})",
        )

    # 2. Settler when behind Deity expansion curve (cap concurrent Settlers so they never pile up!)
    max_concurrent_settlers = 1 if len(state.my_cities) <= 1 else 2
    if (
        city.population >= 2
        and settlers_in_flight < max_concurrent_settlers
        and effective_cities < max(4.0, par.par_cities + 1.0)
    ):
        gap = max(0.5, par.par_cities + 0.5 - effective_cities)
        cost = 80.0 + 30.0 * max(0, effective_cities - 1)
        if has_colonization:
            cost *= 0.67
        if "BUILDING_GOV_WIDE" in city.buildings:
            cost *= 0.67
        val = 110.0 + 45.0 * gap
        _add_cand(
            "UNIT",
            "UNIT_SETTLER",
            val,
            cost,
            {"expansion_gap": round(gap, 2), "base_city_value": round(val, 1)},
            f"확장 템포 확보 개척자 (현재 {effective_cities} vs 기준 {par.par_cities:.1f}도시)",
        )

    # 3. Monument / Voidsingers Old God Obelisk (+4 Faith + Product Slot!)
    if "BUILDING_MONUMENT" not in city.buildings:
        is_void = state.empire.secret_societies.joined == SecretSocietyType.VOIDSINGERS
        val = 115.0 if is_void else 68.0
        _add_cand(
            "BUILDING",
            "BUILDING_MONUMENT",
            val,
            60.0,
            {"culture_loyalty": 68.0, "voidsingers_obelisk_faith_product": 47.0 if is_void else 0.0},
            "고대 신의 오벨리스크 (+4 신앙 + 제품 슬롯!)" if is_void else "기념비 (초반 문화·충성도·국경 확장)",
        )

    # 4. Granary when housing is near cap (prevents 50% growth penalty!)
    if "BUILDING_GRANARY" not in city.buildings and (city.housing - city.population) <= 1.5:
        _add_cand(
            "BUILDING",
            "BUILDING_GRANARY",
            72.0,
            65.0,
            {"housing_relief": 72.0},
            f"곡창 (주거공간 {city.housing:.0f}/인구 {city.population} 한계 해소)",
        )

    # 5. Builder (Feudalism Serfdom +2 charge sync & Monopolies Industry demand!)
    if builder_count < max(2, len(state.my_cities)):
        charges = 5.0 if has_serfdom else 3.0
        monopoly_need = 35.0 if (has_currency and any(
            lx.owned_improved >= 2 and not lx.has_industry
            for lx in state.empire.monopolies.luxuries.values()
        )) else 0.0
        val = 22.0 * charges + unimproved_lux * 12.0 + monopoly_need
        if feud_wait and monopoly_need == 0.0:
            val *= 0.45  # Hold non-urgent builder wave 1-3 turns until Feudalism Serfdom!
        cost = 50.0 + 4.0 * builder_count
        _add_cand(
            "UNIT",
            "UNIT_BUILDER",
            val,
            cost,
            {"charges_value": round(22.0 * charges, 1), "monopoly_industry_need": monopoly_need},
            f"건설자 ({int(charges)}회 충전" + (", 독점 산업 시설 급선무" if monopoly_need else "") + ")",
        )

    # 6. Core Districts (Campus, Commercial Hub, Industrial Zone) via Cluster Solver
    if has_district_slot:
        dist_options: list[tuple[str, bool, float, str]] = [
            ("DISTRICT_CAMPUS", has_writing, 95.0, "캠퍼스 (과학 스노우볼 핵심)"),
            (
                "DISTRICT_COMMERCIAL_HUB",
                has_currency,
                105.0 if (state.modes.monopolies_and_corporations or state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA) else 80.0,
                "상업중심지 (교역로·위대한 상인·독점 기업·황금금고 시너지)",
            ),
            ("DISTRICT_INDUSTRIAL_ZONE", has_apprenticeship, 92.0, "산업구역 (생산력 폭증)"),
        ]
        for d_type, unlocked, base_val, label in dist_options:
            if not unlocked or d_type in city.districts:
                continue
            plan = plan_district_cluster([city], [(city.city_id, d_type)], state, profile)
            if not plan.placements:
                continue
            pl = plan.placements[0]
            val = base_val + pl.adjacency_bonus * 16.0
            _add_cand(
                "DISTRICT",
                d_type,
                val,
                90.0,
                {"district_base": base_val, "adjacency_bonus": round(pl.adjacency_bonus * 16.0, 1)},
                f"{label} @({pl.coord.x},{pl.coord.y}) [인접 +{pl.adjacency_bonus:.0f}]",
                target=pl.coord,
            )

    # 7. Core District Tier-1/2/3 Buildings (Library, Market, Bank/Gilded Vault, University, Stock Exchange)
    if "DISTRICT_CAMPUS" in city.districts and "BUILDING_LIBRARY" not in city.buildings:
        _add_cand("BUILDING", "BUILDING_LIBRARY", 92.0, 90.0, {"science_building": 92.0}, "도서관 (+2 과학 & 위대한 과학자)")
    if (
        has_education
        and "BUILDING_LIBRARY" in city.buildings
        and "BUILDING_UNIVERSITY" not in city.buildings
    ):
        _add_cand("BUILDING", "BUILDING_UNIVERSITY", 195.0, 250.0, {"science_scaling": 195.0}, "대학 (+4 과학 + 주거)")
    if "DISTRICT_COMMERCIAL_HUB" in city.districts and "BUILDING_MARKET" not in city.buildings:
        _add_cand("BUILDING", "BUILDING_MARKET", 125.0, 120.0, {"trade_cap_plus1": 125.0}, "시장 (교역로 +1 & 위대한 상인)")
    if (
        has_banking
        and "BUILDING_MARKET" in city.buildings
        and "BUILDING_BANK" not in city.buildings
        and "BUILDING_GILDED_VAULT" not in city.buildings
    ):
        is_owls = state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA
        b_type = "BUILDING_GILDED_VAULT" if is_owls else "BUILDING_BANK"
        _add_cand(
            "BUILDING",
            b_type,
            245.0 if is_owls else 145.0,
            290.0,
            {"owls_gilded_vault": 245.0 if is_owls else 145.0},
            "황금 금고 (상업 인접=문화 + 항만 교역로 +1!)" if is_owls else "은행 (골드 & 위대한 상인)",
        )
    if (
        has_economics
        and ("BUILDING_BANK" in city.buildings or "BUILDING_GILDED_VAULT" in city.buildings)
        and "BUILDING_STOCK_EXCHANGE" not in city.buildings
    ):
        _add_cand(
            "BUILDING",
            "BUILDING_STOCK_EXCHANGE",
            270.0 if state.modes.monopolies_and_corporations else 170.0,
            330.0,
            {"product_slots_plus2": 100.0 if state.modes.monopolies_and_corporations else 0.0},
            "증권거래소 (독점 기업 제품 슬롯 +2 & 골드 폭증)",
        )

    # 8. S++ Wonder: Kilwa Kisiwani (best wonder in Civ 6 for Science/Culture/Prod!)
    if has_machinery and city.is_capital and "BUILDING_KILWA_KISIWANI" not in city.buildings and state.standard_turn <= 140:
        _add_cand(
            "BUILDING",
            "BUILDING_KILWA_KISIWANI",
            480.0,
            710.0,
            {"kilwa_empire_15pct_multiplier": 480.0},
            "킬와 키시와니 (도시국가 종주국 2개 시 제국 전체 +15% 산출 — S++ 최우선 불가사의)",
        )

    # 9. Monopolies & Corporations: Create Product Project when open product slots exist!
    has_any_corp = any(lx.has_corporation for lx in state.empire.monopolies.luxuries.values())
    empire_open_product_slots = sum(
        max(0, c.product_slots_total - c.product_slots_filled) for c in state.my_cities
    )
    if state.modes.monopolies_and_corporations and has_any_corp and empire_open_product_slots > 0:
        _add_cand(
            "PROJECT",
            "PROJECT_CREATE_CORPORATION_PRODUCT",
            260.0,
            240.0,
            {"product_multiplier_stack": 260.0},
            f"기업 제품(Product) 생산 (제국 빈 제품 슬롯 {empire_open_product_slots}개 — 핵심 도시 산출 % 중첩)",
        )

    if not candidates:
        return None, None

    candidates.sort(key=lambda item: item[0], reverse=True)
    pv = [
        CandidateEval(action=act, score=roi, components=comps, rationale=rsn)
        for roi, act, comps, rsn in candidates[:3]
    ]
    trace = DecisionTrace(
        turn=state.turn,
        subsystem="PRODUCTION_ROI",
        subject=f"City: {city.name}",
        chosen=pv[0],
        alternatives=tuple(pv[1:]),
    )
    return candidates[0][1], trace


def discover_builder_tasks(state: GameState, profile: CivProfile) -> list[BuilderTask]:
    """Scan owned tiles and rank Builder tasks (Repair -> Monopoly Industry -> Luxury -> Magnus Chop -> Mine/Farm)."""
    tasks: list[BuilderTask] = []
    has_currency = _tech_done(state, "TECH_CURRENCY")
    magnus_cities = {
        c.city_id: c.coord
        for c in state.my_cities
        if c.governor_type == "GOVERNOR_THE_RESOURCE_MANAGER"
    }

    for tile in state.tiles.values():
        if tile.owner_id != state.empire.player_id or tile.is_mountain or tile.district is not None:
            continue

        # 1. URGENT: Pillaged tile repair (0 build charge in Civ 6!)
        if tile.is_pillaged and tile.improvement is not None:
            tasks.append(
                BuilderTask(
                    coord=tile.coord,
                    task_kind="REPAIR",
                    improvement_type=tile.improvement,
                    priority=145.0,
                    rationale=f"약탈된 시설({tile.improvement}) 무료 복구",
                )
            )
            continue

        # 2. URGENT: Monopolies Industry on luxury with >=2 copies (Currency unlocked!)
        if (
            state.modes.monopolies_and_corporations
            and has_currency
            and tile.resource in LUXURY_INDUSTRY_BONUSES
            and not tile.has_industry
            and not tile.has_corporation
        ):
            lux_status = state.empire.monopolies.luxuries.get(tile.resource)
            if lux_status is not None and lux_status.owned_total >= 2 and not lux_status.has_industry:
                bonus = LUXURY_INDUSTRY_BONUSES[tile.resource]
                tasks.append(
                    BuilderTask(
                        coord=tile.coord,
                        task_kind="INDUSTRY",
                        improvement_type="IMPROVEMENT_INDUSTRY",
                        priority=round(95.0 * bonus.strategic_weight, 1),
                        rationale=f"독점 산업 시설(Industry) 구축: {tile.resource} ({bonus.category} +{bonus.industry_pct}%)",
                    )
                )
                continue

        # 3. HIGH: Unimproved Luxury or Strategic resource (only if improvement tech is unlocked!)
        if tile.resource is not None and tile.improvement is None and not tile.is_water:
            imp = _improvement_for_tile(tile)
            if _improvement_tech_unlocked(state, imp):
                is_lux = tile.resource in LUXURY_INDUSTRY_BONUSES
                tasks.append(
                    BuilderTask(
                        coord=tile.coord,
                        task_kind="IMPROVE",
                        improvement_type=imp,
                        priority=86.0 if is_lux else 80.0,
                        rationale=f"미개선 자원({tile.resource}) -> {imp}",
                    )
                )
                continue

        # 4. HIGH: Magnus (+50%) Woods Chop (respecting Brazil / Vietnam / Bull Moose preserve!)
        if (
            tile.feature == "FEATURE_FOREST"
            and tile.improvement is None
            and tile.resource is None
            and _improvement_tech_unlocked(state, "IMPROVEMENT_MINE")
            and not profile.district_rules.require_feature_woods_rainforest_marsh
            and profile.settle_modifiers.appeal_priority < 0.8
            and magnus_cities
        ):
            near_magnus = any(
                hex_distance(tile.coord, mc, map_width=state.map_width, wrap_x=state.wrap_x) <= 3
                for mc in magnus_cities.values()
            )
            if near_magnus:
                tasks.append(
                    BuilderTask(
                        coord=tile.coord,
                        task_kind="MAGNUS_CHOP",
                        improvement_type=None,
                        priority=76.0,
                        rationale="마그누스(+50%) 숲 벌목 가속",
                    )
                )
                continue

        # 5. NORMAL: Hills Mine (requires Mining) or Flatland Farm (always unlocked)
        if tile.improvement is None and not tile.is_water and tile.resource is None:
            if tile.is_hills and _improvement_tech_unlocked(state, "IMPROVEMENT_MINE"):
                tasks.append(
                    BuilderTask(
                        coord=tile.coord,
                        task_kind="IMPROVE",
                        improvement_type="IMPROVEMENT_MINE",
                        priority=56.0,
                        rationale="언덕 광산 (+생산력 & 도제제도 유레카)",
                    )
                )
            elif tile.terrain in {"TERRAIN_GRASS", "TERRAIN_PLAINS"} and tile.feature is None:
                tasks.append(
                    BuilderTask(
                        coord=tile.coord,
                        task_kind="IMPROVE",
                        improvement_type="IMPROVEMENT_FARM",
                        priority=46.0,
                        rationale="평지 농장 (+식량/주거 & 봉건제 영감)",
                    )
                )

    tasks.sort(key=lambda t: t.priority, reverse=True)
    return tasks


def _improvement_tech_unlocked(state: GameState, imp: str) -> bool:
    """Return True if the tech required for `imp` is unlocked (or omitted in sparse unit tests)."""
    req_map = {
        "IMPROVEMENT_MINE": "TECH_MINING",
        "IMPROVEMENT_PASTURE": "TECH_ANIMAL_HUSBANDRY",
        "IMPROVEMENT_CAMP": "TECH_ANIMAL_HUSBANDRY",
        "IMPROVEMENT_PLANTATION": "TECH_IRRIGATION",
        "IMPROVEMENT_QUARRY": "TECH_MASONRY",
        "IMPROVEMENT_FISHING_BOATS": "TECH_SAILING",
        "IMPROVEMENT_LUMBER_MILL": "TECH_MACHINERY",
    }
    req = req_map.get(imp)
    if req is None or req not in state.empire.techs:
        return True
    return _tech_done(state, req)


def plan_builder_actions(
    state: GameState,
    profile: CivProfile,
    *,
    already_handled_units: frozenset[int] = frozenset(),
) -> tuple[list[Action], list[DecisionTrace]]:
    """Assign each free Builder to flee immediate danger or execute its highest priority task."""
    builders = [
        u
        for u in state.my_units
        if u.build_charges > 0 and u.moves_remaining > 0 and u.unit_id not in already_handled_units
    ]
    if not builders:
        return [], []

    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    claimed_coords: set[HexCoord] = set()
    reserved_steps: set[HexCoord] = set()
    safe_builders: list[UnitState] = []

    # 0. Anti-Barbarian Civilian Safety: unescorted Builders within <=2 tiles of hostile combat MUST flee!
    for builder in builders:
        has_escort = any(
            not u.is_civilian and not u.is_religious and u.coord == builder.coord
            for u in state.my_units
        )
        if not has_escort and enemy_combat:
            min_e = min(
                hex_distance(builder.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for e in enemy_combat
            )
            if min_e <= 2:
                flee = _flee_builder_from_hostiles(
                    builder, enemy_combat, state, reserved_steps=reserved_steps
                )
                if flee is not None:
                    reserved_steps.add(flee)
                    act = UnitMoveAction(unit_id=builder.unit_id, target=flee)
                    actions.append(act)
                    traces.append(
                        DecisionTrace(
                            turn=state.turn,
                            subsystem="BUILDER_SAFETY",
                            subject=f"Builder #{builder.unit_id}",
                            chosen=CandidateEval(
                                action=act,
                                score=98.0,
                                components={"barbarian_evasion": 98.0},
                                rationale=f"적 전투 유닛 {min_e}타일 접근 -> 건설자 안전 대피 @({flee.x},{flee.y})",
                            ),
                        )
                    )
                    continue
        safe_builders.append(builder)

    tasks = discover_builder_tasks(state, profile)
    if not tasks:
        return actions, traces

    for builder in safe_builders:
        scored: list[tuple[float, BuilderTask]] = []
        for task in tasks:
            if task.coord in claimed_coords:
                continue
            if enemy_combat and any(
                hex_distance(task.coord, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 1
                for e in enemy_combat
            ):
                continue
            d = hex_distance(
                builder.coord, task.coord, map_width=state.map_width, wrap_x=state.wrap_x
            )
            eff_score = task.priority - d * 6.5
            scored.append((eff_score, task))
        if not scored:
            continue
        scored.sort(key=lambda item: item[0], reverse=True)
        best_sc, best_task = scored[0]
        claimed_coords.add(best_task.coord)

        act_b: Action | None = None
        if builder.coord == best_task.coord:
            if best_task.task_kind == "MAGNUS_CHOP":
                act_b = UnitHarvestAction(unit_id=builder.unit_id)
            elif best_task.improvement_type is not None:
                act_b = UnitBuildImprovementAction(
                    unit_id=builder.unit_id, improvement_type=best_task.improvement_type
                )
        else:
            step = _step_builder_toward(
                builder, best_task.coord, state, reserved_steps=reserved_steps
            )
            if step is not None:
                reserved_steps.add(step)
                act_b = UnitMoveAction(unit_id=builder.unit_id, target=step)

        if act_b is not None:
            actions.append(act_b)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="BUILDER_MONOPOLY",
                    subject=f"Builder #{builder.unit_id} (잔여 {builder.build_charges}회)",
                    chosen=CandidateEval(
                        action=act_b,
                        score=round(best_sc, 2),
                        components={"task_priority": best_task.priority},
                        rationale=f"{best_task.rationale} @({best_task.coord.x},{best_task.coord.y})",
                    ),
                )
            )

    return actions, traces


def _flee_builder_from_hostiles(
    builder: UnitState,
    enemy_combat: list[UnitState],
    state: GameState,
    *,
    reserved_steps: set[HexCoord],
) -> HexCoord | None:
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    other_civs = {
        u.coord
        for u in state.my_units
        if u.is_civilian and u.unit_id != builder.unit_id and u.coord != builder.coord
    }
    best: HexCoord | None = None
    best_sc = -999.0
    for nb in builder.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        t = state.tile_at(nb)
        if t is None or tile_movement_cost(t) is None:
            continue
        if nb in enemy_coords or nb in other_civs or nb in reserved_steps:
            continue
        min_e = min(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x)
            for e in enemy_combat
        )
        min_c = min(
            (
                hex_distance(nb, c.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                for c in state.my_cities
            ),
            default=0,
        )
        sc = float(min_e) * 10.0 - float(min_c) * 1.5
        if sc > best_sc:
            best_sc = sc
            best = nb
    return best


def _step_builder_toward(
    builder: UnitState,
    goal: HexCoord,
    state: GameState,
    *,
    reserved_steps: set[HexCoord] | None = None,
) -> HexCoord | None:
    enemy_combat = [e for e in state.visible_enemy_units if not e.is_civilian and not e.is_religious]
    enemy_coords = {e.coord for e in state.visible_enemy_units}
    other_civs = {
        u.coord
        for u in state.my_units
        if u.is_civilian and u.unit_id != builder.unit_id and u.coord != builder.coord
    }
    taken = reserved_steps or set()
    best: HexCoord | None = None
    best_d = hex_distance(builder.coord, goal, map_width=state.map_width, wrap_x=state.wrap_x)
    for nb in builder.coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    ):
        t = state.tile_at(nb)
        if t is None or tile_movement_cost(t) is None:
            continue
        if nb in enemy_coords or nb in other_civs or nb in taken:
            continue
        if any(
            hex_distance(nb, e.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 1
            for e in enemy_combat
        ):
            continue
        d = hex_distance(nb, goal, map_width=state.map_width, wrap_x=state.wrap_x)
        if d < best_d:
            best_d = d
            best = nb
    return best


def plan_gold_spending(
    state: GameState,
    profile: CivProfile,
    *,
    already_handled_units: frozenset[int] = frozenset(),
    settlers_in_flight: int = 0,
    traders_in_flight: int = 0,
    under_threat: bool = False,
) -> tuple[list[Action], list[DecisionTrace], set[int]]:
    """Spend accumulated treasury gold actively on upgrades, defense, tempo units, buildings & key tiles."""
    from vic6.domain.actions import (
        CityPurchaseAction,
        CityPurchaseTileAction,
        UnitUpgradeAction,
    )

    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    upgraded_ids: set[int] = set()
    if not state.my_cities:
        return actions, traces, upgraded_ids

    gold = float(state.empire.treasury_gold)
    # Online speed costs ~0.5x Standard; keep a small reserve for delegations/emergencies.
    speed_mult = 0.55 if state.game_speed == "GAMESPEED_ONLINE" else 1.0
    reserve = 40.0 if state.standard_turn <= 50 else 80.0
    par = deity_par_targets(state.standard_turn)

    # 1. HIGHEST ROI IN CIV 6: Combat Unit Upgrades inside our own territory!
    upgrade_rules: dict[str, tuple[str, float]] = {
        "UNIT_SLINGER": ("TECH_ARCHERY", 60.0 * speed_mult),
        "UNIT_WARRIOR": ("TECH_IRON_WORKING", 110.0 * speed_mult),
        "UNIT_ARCHER": ("TECH_MACHINERY", 190.0 * speed_mult),
        "UNIT_SCOUT": ("TECH_MACHINERY", 130.0 * speed_mult),
        "UNIT_SWORDSMAN": ("TECH_APPRENTICESHIP", 180.0 * speed_mult),
    }
    for u in state.my_units:
        if u.unit_id in already_handled_units or u.moves_remaining <= 0:
            continue
        rule = upgrade_rules.get(u.unit_type)
        if rule is None:
            continue
        req_tech, est_cost = rule
        if not _tech_done(state, req_tech) or gold < est_cost + 25.0:
            continue
        t = state.tile_at(u.coord)
        if t is None or t.owner_id != state.empire.player_id:
            continue
        act_u = UnitUpgradeAction(unit_id=u.unit_id)
        actions.append(act_u)
        upgraded_ids.add(u.unit_id)
        gold -= est_cost
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="GOLD_SPENDING",
                subject=f"Unit #{u.unit_id} ({u.unit_type})",
                chosen=CandidateEval(
                    action=act_u,
                    score=94.0,
                    components={"upgrade_power_spike": 94.0},
                    rationale=f"골드 업그레이드 ({u.unit_type}, ~{est_cost:.0f}G)",
                ),
            )
        )

    # 2. Emergency Ranged Defender Purchase when hostile units approach within 4 tiles
    has_archery = _tech_done(state, "TECH_ARCHERY")
    ranged_item = "UNIT_ARCHER" if has_archery else "UNIT_SLINGER"
    ranged_cost = (240.0 if has_archery else 140.0) * speed_mult
    ranged_count = sum(
        1 for u in state.my_units if u.ranged_strength > 0 or u.unit_type in ("UNIT_SLINGER", "UNIT_ARCHER")
    )
    if under_threat and ranged_count < 3 and gold >= ranged_cost:
        target_city = state.my_cities[0]
        act_def = CityPurchaseAction(
            city_id=target_city.city_id,
            currency="YIELD_GOLD",
            item_kind="UNIT",
            item_type=ranged_item,
        )
        actions.append(act_def)
        gold -= ranged_cost
        ranged_count += 1
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="GOLD_SPENDING",
                subject=f"City: {target_city.name}",
                chosen=CandidateEval(
                    action=act_def,
                    score=92.0,
                    components={"defense_buy": 92.0},
                    rationale=f"위협 대비 원거리 유닛 골드 즉시 구매 ({ranged_item})",
                ),
            )
        )

    # 3. Tempo Unit Purchases (Trader -> Settler -> Builder)
    occupied_civ_coords = {
        u.coord for u in state.my_units if u.is_civilian and u.unit_type not in ("UNIT_TRADER", "UNIT_SPY")
    }
    idle_trade_slots = max(
        0, state.empire.trade_routes_cap - state.empire.trade_routes_used - traders_in_flight
    )
    trader_cost = 160.0 * speed_mult
    if (
        idle_trade_slots > 0
        and _civic_done(state, "CIVIC_FOREIGN_TRADE")
        and gold >= reserve + trader_cost
    ):
        c0 = state.my_cities[0]
        act_tr = CityPurchaseAction(
            city_id=c0.city_id, currency="YIELD_GOLD", item_kind="UNIT", item_type="UNIT_TRADER"
        )
        actions.append(act_tr)
        gold -= trader_cost
        traces.append(
            DecisionTrace(
                turn=state.turn,
                subsystem="GOLD_SPENDING",
                subject=f"City: {c0.name}",
                chosen=CandidateEval(
                    action=act_tr,
                    score=88.0,
                    components={"trader_tempo": 88.0},
                    rationale="유휴 교역로 상인 골드 즉시 구매",
                ),
            )
        )

    effective_cities = len(state.my_cities) + settlers_in_flight
    max_concurrent_settlers = 1 if len(state.my_cities) <= 1 else 2
    settler_cost = (320.0 + 120.0 * max(0, effective_cities - 1)) * speed_mult
    if (
        settlers_in_flight < max_concurrent_settlers
        and effective_cities < max(4.0, par.par_cities)
        and gold >= reserve + settler_cost
    ):
        pop2_cities = [
            c for c in state.my_cities if c.population >= 2 and c.coord not in occupied_civ_coords
        ]
        if pop2_cities:
            scity = max(pop2_cities, key=lambda c: c.population)
            act_set = CityPurchaseAction(
                city_id=scity.city_id,
                currency="YIELD_GOLD",
                item_kind="UNIT",
                item_type="UNIT_SETTLER",
            )
            actions.append(act_set)
            gold -= settler_cost
            effective_cities += 1
            occupied_civ_coords.add(scity.coord)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="GOLD_SPENDING",
                    subject=f"City: {scity.name}",
                    chosen=CandidateEval(
                        action=act_set,
                        score=86.0,
                        components={"settler_gold_snowball": 86.0},
                        rationale=f"개척자 골드 구매 (확장 가속: 현재 {effective_cities - 1} -> {effective_cities}도시)",
                    ),
                )
            )

    builder_count = sum(1 for u in state.my_units if u.build_charges > 0)
    builder_cost = (200.0 + 16.0 * builder_count) * speed_mult
    if builder_count < max(2, len(state.my_cities)) and gold >= reserve + builder_cost:
        free_b_cities = [c for c in state.my_cities if c.coord not in occupied_civ_coords]
        if free_b_cities:
            bcity = free_b_cities[0]
            act_b = CityPurchaseAction(
                city_id=bcity.city_id,
                currency="YIELD_GOLD",
                item_kind="UNIT",
                item_type="UNIT_BUILDER",
            )
            actions.append(act_b)
            gold -= builder_cost
            occupied_civ_coords.add(bcity.coord)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="GOLD_SPENDING",
                    subject=f"City: {bcity.name}",
                    chosen=CandidateEval(
                        action=act_b,
                        score=82.0,
                        components={"builder_tempo": 82.0},
                        rationale="건설자 골드 구매 (자원/타일 개발 가속)",
                    ),
                )
            )

    # 4. Core Tempo Buildings in newest / lowest-population cities (Monument, Granary, Library, Market)
    building_shop: tuple[tuple[str, float, str | None], ...] = (
        ("BUILDING_MONUMENT", 240.0 * speed_mult, None),
        ("BUILDING_GRANARY", 260.0 * speed_mult, None),
        ("BUILDING_LIBRARY", 360.0 * speed_mult, "DISTRICT_CAMPUS"),
        ("BUILDING_MARKET", 480.0 * speed_mult, "DISTRICT_COMMERCIAL_HUB"),
    )
    for b_type, b_cost, req_dist in building_shop:
        if gold < reserve + b_cost + 40.0:
            continue
        for city in sorted(state.my_cities, key=lambda c: c.population):
            if b_type in city.buildings or city.current_production == b_type:
                continue
            if req_dist is not None and req_dist not in city.districts:
                continue
            if b_type == "BUILDING_GRANARY" and (city.housing - city.population) > 2.0:
                continue
            act_bldg = CityPurchaseAction(
                city_id=city.city_id,
                currency="YIELD_GOLD",
                item_kind="BUILDING",
                item_type=b_type,
            )
            actions.append(act_bldg)
            gold -= b_cost
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="GOLD_SPENDING",
                    subject=f"City: {city.name}",
                    chosen=CandidateEval(
                        action=act_bldg,
                        score=78.0,
                        components={"building_gold_tempo": 78.0},
                        rationale=f"핵심 내정 건물 골드 즉시 구매: {b_type}",
                    ),
                )
            )
            break

    # 5. High-Value Adjacent Tile Purchase (Luxury/Strategic or 2F2P+ ring-2 tile)
    tile_cost = 100.0 * speed_mult
    if gold >= reserve + tile_cost + 30.0:
        best_tile_buy: tuple[float, CityState, HexCoord] | None = None
        for city in state.my_cities:
            for t in state.tiles.values():
                if t.owner_id is not None or t.is_mountain or t.is_water:
                    continue
                d = hex_distance(city.coord, t.coord, map_width=state.map_width, wrap_x=state.wrap_x)
                if not (2 <= d <= 3):
                    continue
                # Must be adjacent to an already-owned tile!
                adj_owned = any(
                    (nt := state.tile_at(nb)) is not None and nt.owner_id == state.empire.player_id
                    for nb in t.coord.neighbors(
                        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
                    )
                )
                if not adj_owned:
                    continue
                val = 0.0
                if t.resource in LUXURY_INDUSTRY_BONUSES:
                    val += 40.0
                elif t.resource is not None:
                    val += 28.0
                if t.yields.food >= 2.0 and t.yields.production >= 2.0:
                    val += 22.0
                if val >= 22.0 and (best_tile_buy is None or val > best_tile_buy[0]):
                    best_tile_buy = (val, city, t.coord)
        if best_tile_buy is not None:
            sc_t, c_buy, coord_buy = best_tile_buy
            act_tile = CityPurchaseTileAction(city_id=c_buy.city_id, target=coord_buy)
            actions.append(act_tile)
            gold -= tile_cost
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="GOLD_SPENDING",
                    subject=f"City: {c_buy.name}",
                    chosen=CandidateEval(
                        action=act_tile,
                        score=sc_t,
                        components={"tile_purchase": sc_t},
                        rationale=f"핵심 자원/고산출 타일 골드 매입 @({coord_buy.x},{coord_buy.y})",
                    ),
                )
            )

    return actions, traces, upgraded_ids
