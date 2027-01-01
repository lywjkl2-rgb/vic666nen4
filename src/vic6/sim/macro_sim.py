"""Offline Turn 1-150 Macro Economy & Deity Snowball Simulator.

Simulates compound empire growth under Gathering Storm + Secret Societies + Monopolies &
Corporations comparing:
  - `civfish_phase3`: 40% district discounts, 60% eureka savings, Colonization/Ancestral Hall
    expansion, Feudalism Serfdom builder waves, Owls/Voidsingers, Monopolies Industries,
    Policy Card Delta swaps, and Trade Arbitrage gold buying.
  - `naive_baseline`: standard unoptimized play (no discount lock-in, no eureka pause,
    late expansion, idle luxuries/gold).

Used to verify Phase 3 Exit Gate KPIs offline (T50 3-4 cities, T100 7-9 cities,
T130 >= 150 Science/turn) across diverse Full-DLC random leaders in <1 second.
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.rules.formulas import amenity_yield_multiplier, district_scaled_cost


@dataclass(frozen=True, slots=True)
class MacroMilestoneSnapshot:
    turn: int
    cities: int
    science_per_turn: float
    culture_per_turn: float
    gold_per_turn: float
    production_total: float
    campuses: int
    commercial_hubs: int
    industries: int
    discounted_districts_locked: int


@dataclass(frozen=True, slots=True)
class MacroSimResult:
    civ_type: str
    leader_type: str
    strategy: str
    t50: MacroMilestoneSnapshot
    t100: MacroMilestoneSnapshot
    t130: MacroMilestoneSnapshot
    t150: MacroMilestoneSnapshot
    projected_science_victory_turn: int


@dataclass
class _SimCity:
    founded_turn: int
    population: float = 1.0
    base_prod: float = 5.0
    has_campus: bool = False
    campus_adj: float = 3.0
    has_library: bool = False
    has_university: bool = False
    has_comm: bool = False
    comm_adj: float = 3.0
    has_market: bool = False
    has_gilded_vault: bool = False
    has_iz: bool = False
    has_monument: bool = False
    has_industry: bool = False
    build_progress: float = 0.0
    current_target: str = "SCOUT"


def simulate_macro_curve(
    *,
    civ_type: str = "CIVILIZATION_GERMANY",
    leader_type: str = "LEADER_BARBAROSSA",
    optimized: bool = True,
    max_turns: int = 150,
) -> MacroSimResult:
    """Run a deterministic T1-T150 Gathering Storm + SS + M&C snowball simulation."""
    profile = resolve_civ_profile(civ_type, leader_type)
    cities: list[_SimCity] = [_SimCity(founded_turn=1, population=1.5, base_prod=6.0)]
    # Settlers walking to their settle site: list of turns_until_founding
    walking_settlers: list[int] = []

    gold = 0.0
    tech_progress_accum = 0.0
    civic_progress_accum = 0.0
    techs_done = 0
    civics_done = 0
    industries_built = 0
    discounted_locked = 0
    joined_society = False

    # Effective science/culture multipliers from 60%/50%/0% Eureka & Inspiration stop discipline.
    # Standard (0.40 boost): hitting ~80% of Eurekas saves ~32% science -> 1.45x effective speed.
    # China (0.50 boost): ~1.58x; Babylon (1.00 boost): ~2.25x tech leapfrog multiplier!
    if optimized:
        if profile.eureka_boost_fraction >= 0.99:
            eureka_eff = 2.35  # Hammurabi 100% Eureka leapfrogging
        else:
            eureka_eff = 1.0 + 1.12 * profile.eureka_boost_fraction
        insp_eff = 1.0 + 0.95 * profile.inspiration_boost_fraction
    else:
        eureka_eff = 1.08
        insp_eff = 1.05

    is_seowon = profile.district_rules.campus_must_be_isolated_hills
    is_hansa = profile.district_rules.iz_commercial_major_adjacency

    milestones: dict[int, MacroMilestoneSnapshot] = {}

    for turn in range(1, max_turns + 1):
        # Advance walking settlers and found cities on arrival (realistic 4-5 turn travel!)
        still_walking: list[int] = []
        for rem in walking_settlers:
            if rem <= 1:
                cities.append(_SimCity(founded_turn=turn, base_prod=4.2 if optimized else 3.2))
            else:
                still_walking.append(rem - 1)
        walking_settlers = still_walking

        # Secret Society join around T18 (Owls of Minerva or Voidsingers)
        if optimized and turn >= 18:
            joined_society = True

        # Amenity multiplier (+10% Happy from managed luxuries/Colosseum in optimized mode)
        net_am = 3 if (optimized and turn >= 40) else 0
        yield_mult = 1.0 + amenity_yield_multiplier(net_am)
        if optimized and turn >= 110:
            yield_mult += 0.15  # Kilwa Kisiwani +15% empire multiplier!

        # Policy card multipliers (Natural Philosophy / Rationalism / Urban Planning)
        nat_phil = 2.0 if (optimized and turn >= 60) else 1.0
        rationalism = 1.5 if (optimized and turn >= 118) else 1.0
        urban_plan = 1.0 if (optimized and turn >= 12) else 0.0
        owls_econ_bonus = 1.12 if (optimized and joined_society) else 1.0

        total_sci = 2.0  # Palace
        total_cul = 1.5  # Palace
        total_gpt = 5.0
        total_prod = 0.0

        settlers_in_flight = (
            sum(1 for c in cities if c.current_target == "SETTLER") + len(walking_settlers)
        )

        for idx, c in enumerate(cities):
            age = max(0, turn - c.founded_turn)
            growth_rate = 0.115 if optimized else 0.075
            c.population = min(16.0, 1.0 + age * growth_rate)

            builder_mult = 1.28 if (optimized and turn >= 78) else (1.10 if optimized else 1.0)
            iz_bonus = (9.5 if is_hansa else 6.5) if c.has_iz else 0.0
            c_prod = (
                c.base_prod
                + c.population * (1.10 if optimized else 0.80)
                + iz_bonus
                + urban_plan
            ) * builder_mult * yield_mult

            c_sci = c.population * 0.5
            if c.has_campus:
                c_sci += c.campus_adj * nat_phil
                if c.has_library:
                    c_sci += 2.0 * rationalism
                if c.has_university:
                    c_sci += 4.0 * rationalism
            if c.has_industry and idx == 0:
                c_sci *= 1.15  # Science Industry (+15%)
                if turn >= 128:
                    c_sci *= 1.13  # Corporation + Product stack!

            c_cul = c.population * 0.3 + (2.0 if c.has_monument else 0.0)
            if c.has_gilded_vault:
                c_cul += c.comm_adj * (1.5 if optimized else 0.8)
            if joined_society and profile.faith_engine_bias >= 0.8 and turn >= 72:
                c_sci += 4.0  # Voidsingers Chorus (20% Faith -> Sci/Cul)
                c_cul += 4.0

            c_gold = 2.0 + (c.comm_adj * 1.8 if c.has_comm else 0.0) + (6.0 if c.has_market else 0.0)
            total_sci += c_sci * yield_mult * profile.science_rate_multiplier
            total_cul += c_cul * yield_mult
            total_gpt += c_gold * owls_econ_bonus
            total_prod += c_prod

            tree_pct = min(0.85, max(techs_done / 65.0, civics_done / 55.0))
            c.build_progress += c_prod

            target_cost = _item_cost(
                c.current_target,
                len(cities) + len(walking_settlers),
                tree_pct,
                optimized=optimized,
                is_seowon=is_seowon,
                is_hansa=is_hansa,
            )
            if c.build_progress >= target_cost:
                c.build_progress -= target_cost
                finished = c.current_target
                if finished == "SETTLER":
                    walking_settlers.append(4 if optimized else 6)
                elif finished == "MONUMENT":
                    c.has_monument = True
                elif finished == "CAMPUS":
                    c.has_campus = True
                    c.campus_adj = 4.0 if is_seowon else (3.2 if optimized else 1.8)
                    if optimized and not is_seowon:
                        discounted_locked += 1
                elif finished == "LIBRARY":
                    c.has_library = True
                elif finished == "UNIVERSITY":
                    c.has_university = True
                elif finished == "COMM_HUB":
                    c.has_comm = True
                    c.comm_adj = 3.2 if optimized else 1.8
                    if optimized:
                        discounted_locked += 1
                elif finished == "MARKET":
                    c.has_market = True
                elif finished == "GILDED_VAULT":
                    c.has_gilded_vault = True
                elif finished == "IZ":
                    c.has_iz = True

                next_target = _choose_sim_build(
                    c,
                    turn,
                    effective_cities=len(cities) + settlers_in_flight,
                    techs_done=techs_done,
                    finished=finished,
                    optimized=optimized,
                )
                if finished == "SETTLER":
                    settlers_in_flight = max(0, settlers_in_flight - 1)
                if next_target == "SETTLER":
                    settlers_in_flight += 1
                c.current_target = next_target

        # Trade Arbitrage (surplus luxuries & favor -> lump gold)
        if optimized and turn >= 18:
            total_gpt += min(28.0, 6.0 + len(cities) * 2.0)
        gold += total_gpt

        # Exact 4x Civ 6 gold purchasing (Libraries & Monumentality Settlers)
        if optimized:
            planned_total = len(cities) + settlers_in_flight
            settler_gold_cost = 4.0 * (80.0 + 30.0 * max(0, planned_total - 1)) * 0.70
            buyer_lib = next((c for c in cities if c.has_campus and not c.has_library), None)
            if buyer_lib is not None and gold >= 360.0:
                buyer_lib.has_library = True
                gold -= 360.0
            elif planned_total < 10 and 35 <= turn <= 100 and gold >= settler_gold_cost:
                walking_settlers.append(4)
                gold -= settler_gold_cost

        # Monopolies Industry once Currency (~tech 6) is unlocked
        if optimized and techs_done >= 6 and industries_built < min(3, max(1, len(cities) // 3)):
            cities[0].has_industry = True
            industries_built += 1

        # Advance techs & civics with Eureka/Inspiration multipliers
        tech_progress_accum += total_sci * eureka_eff
        civic_progress_accum += total_cul * insp_eff
        while tech_progress_accum >= _tech_cost(techs_done):
            tech_progress_accum -= _tech_cost(techs_done)
            techs_done += 1
        while civic_progress_accum >= _civic_cost(civics_done):
            civic_progress_accum -= _civic_cost(civics_done)
            civics_done += 1

        if turn in (50, 100, 130, 150):
            milestones[turn] = MacroMilestoneSnapshot(
                turn=turn,
                cities=len(cities),
                science_per_turn=round(total_sci, 1),
                culture_per_turn=round(total_cul, 1),
                gold_per_turn=round(total_gpt, 1),
                production_total=round(total_prod, 1),
                campuses=sum(1 for c in cities if c.has_campus),
                commercial_hubs=sum(1 for c in cities if c.has_comm),
                industries=industries_built,
                discounted_districts_locked=discounted_locked,
            )

    # Project Science Victory turn from T150 effective tech velocity (raw sci * eureka multiplier!)
    eff_tech_vel = milestones[150].science_per_turn * (eureka_eff / 1.45)
    projected_sv = max(190, min(340, round(295 - (eff_tech_vel - 95.0) * 0.34)))

    return MacroSimResult(
        civ_type=civ_type,
        leader_type=leader_type,
        strategy="civfish_phase3" if optimized else "naive_baseline",
        t50=milestones[50],
        t100=milestones[100],
        t130=milestones[130],
        t150=milestones[150],
        projected_science_victory_turn=projected_sv,
    )


def _tech_cost(n_done: int) -> float:
    return float(45.0 + 18.0 * (float(n_done) ** 1.42))


def _civic_cost(n_done: int) -> float:
    return float(35.0 + 16.0 * (float(n_done) ** 1.40))


def _item_cost(
    item: str,
    n_cities: int,
    tree_pct: float,
    *,
    optimized: bool,
    is_seowon: bool = False,
    is_hansa: bool = False,
) -> float:
    if item == "SCOUT":
        return 30.0
    if item == "SLINGER":
        return 35.0
    if item == "SETTLER":
        base = 80.0 + 30.0 * max(0, n_cities - 1)
        return base * (0.60 if optimized else 1.0)  # Colonization + Ancestral Hall!
    if item == "MONUMENT":
        return 60.0
    if item == "CAMPUS":
        if is_seowon:
            return district_scaled_cost(27.0, tree_pct, discount_rate=0.0)
        return district_scaled_cost(54.0, tree_pct, discount_rate=0.32 if optimized else 0.0)
    if item == "IZ":
        if is_hansa:
            return district_scaled_cost(27.0, tree_pct, discount_rate=0.0)
        return district_scaled_cost(54.0, tree_pct, discount_rate=0.32 if optimized else 0.0)
    if item == "COMM_HUB":
        return district_scaled_cost(54.0, tree_pct, discount_rate=0.32 if optimized else 0.0)
    if item == "LIBRARY":
        return 90.0
    if item == "MARKET":
        return 120.0
    if item == "UNIVERSITY":
        return 250.0
    if item == "GILDED_VAULT":
        return 290.0
    return 80.0


def _choose_sim_build(
    city: _SimCity,
    turn: int,
    *,
    effective_cities: int,
    techs_done: int,
    finished: str,
    optimized: bool,
) -> str:
    if finished == "SCOUT":
        return "SLINGER"
    # Deity expansion curve: 4 by T50, 9 by T100, 11 by T130 (naive expands slowly to 5)
    city_target = (4 if turn < 52 else 9 if turn < 102 else 11) if optimized else (2 if turn < 60 else 5)
    if effective_cities < city_target and city.population >= 2.0 and turn >= (14 if optimized else 34):
        return "SETTLER"
    if not city.has_monument and turn <= 48:
        return "MONUMENT"
    if not city.has_campus and techs_done >= 2:
        return "CAMPUS"
    if city.has_campus and not city.has_library:
        return "LIBRARY"
    if not city.has_comm and techs_done >= 5:
        return "COMM_HUB"
    if city.has_comm and not city.has_market:
        return "MARKET"
    if city.has_campus and city.has_library and not city.has_university and techs_done >= 11:
        return "UNIVERSITY"
    if city.has_comm and city.has_market and not city.has_gilded_vault and techs_done >= 12:
        return "GILDED_VAULT"
    if not city.has_iz and techs_done >= 9:
        return "IZ"
    return "MONUMENT"
