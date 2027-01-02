"""40% District Discount Lock-In & 60% Eureka/Inspiration Stop Tech/Civic Scheduler.

Implements two of the strongest hidden mathematical edges in Civilization VI:
1. Dynamic Eureka/Inspiration Pause: halts research at `1 - boost_fraction` (60% std,
   50% China, 0% Babylon Hammurabi) when a boost is achievable, saving up to 40% of
   total game Science & Culture.
2. Exact 40%/25% District Discount Exploitation:
   - Defers non-essential district-unlocking techs when doing so would break `B >= A`.
   - Locks in discounted districts immediately in the LOWEST-production eligible cities
     (pop >= 1 + 3 * current_specialty_districts) to maximize turns saved empire-wide.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from vic6.domain.actions import Action, CitySetProductionAction, SetCivicAction, SetTechAction
from vic6.domain.state import CityState, GameState, TechCivicItemProgress
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.economy.district_solver import plan_district_cluster
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import district_scaled_cost, evaluate_district_discount
from vic6.rules.game_data import SPECIALTY_DISTRICTS, UNIQUE_DISTRICT_TO_BASE

# Which tech/civic unlocks which specialty district (used to protect B >= A discount ratio).
TECH_UNLOCKS_SPECIALTY_DISTRICT: dict[str, str] = {
    "TECH_ASTROLOGY": "DISTRICT_HOLY_SITE",
    "TECH_WRITING": "DISTRICT_CAMPUS",
    "TECH_BRONZE_WORKING": "DISTRICT_ENCAMPMENT",
    "TECH_CELESTIAL_NAVIGATION": "DISTRICT_HARBOR",
    "TECH_CURRENCY": "DISTRICT_COMMERCIAL_HUB",
    "TECH_APPRENTICESHIP": "DISTRICT_INDUSTRIAL_ZONE",
    "TECH_MATHEMATICS": "DISTRICT_DIPLOMATIC_QUARTER",
    "TECH_FLIGHT": "DISTRICT_AERODROME",
}

CIVIC_UNLOCKS_SPECIALTY_DISTRICT: dict[str, str] = {
    "CIVIC_MYSTICISM": "DISTRICT_PRESERVE",
    "CIVIC_STATE_WORKFORCE": "DISTRICT_GOVERNMENT",
    "CIVIC_DRAMA_POETRY": "DISTRICT_THEATER",
    "CIVIC_GAMES_RECREATION": "DISTRICT_ENTERTAINMENT_COMPLEX",
    "CIVIC_NATURAL_HISTORY": "DISTRICT_WATER_ENTERTAINMENT_COMPLEX",
}

# Reliably achievable Deity Eurekas & Inspirations worth stopping at 60% for.
RELIABLE_EUREKA_TECHS: frozenset[str] = frozenset(
    {
        "TECH_ARCHERY",
        "TECH_WRITING",
        "TECH_IRRIGATION",
        "TECH_MASONRY",
        "TECH_BRONZE_WORKING",
        "TECH_WHEEL",
        "TECH_CURRENCY",
        "TECH_HORSEBACK_RIDING",
        "TECH_IRON_WORKING",
        "TECH_ENGINEERING",
        "TECH_APPRENTICESHIP",
        "TECH_MACHINERY",
        "TECH_EDUCATION",
        "TECH_PRINTING",
        "TECH_INDUSTRIALIZATION",
        "TECH_ECONOMICS",
        "TECH_CHEMISTRY",
        "TECH_FLIGHT",
        "TECH_ROCKETRY",
    }
)

RELIABLE_INSPIRATION_CIVICS: frozenset[str] = frozenset(
    {
        "CIVIC_CRAFTSMANSHIP",
        "CIVIC_FOREIGN_TRADE",
        "CIVIC_EARLY_EMPIRE",
        "CIVIC_STATE_WORKFORCE",
        "CIVIC_POLITICAL_PHILOSOPHY",
        "CIVIC_MILITARY_TRADITION",
        "CIVIC_DRAMA_POETRY",
        "CIVIC_FEUDALISM",
        "CIVIC_CIVIL_SERVICE",
        "CIVIC_GUILDS",
        "CIVIC_MEDIEVAL_FAIRES",
        "CIVIC_MERCANTILISM",
        "CIVIC_HUMANISM",
        "CIVIC_ENLIGHTENMENT",
        "CIVIC_URBANIZATION",
        "CIVIC_GLOBALIZATION",
    }
)

# Priority Deity Science + Monopolies & Corporations Tech/Civic paths.
SCIENCE_MONOPOLY_TECH_PRIORITY: tuple[str, ...] = (
    "TECH_ANIMAL_HUSBANDRY",
    "TECH_MINING",
    "TECH_POTTERY",
    "TECH_WRITING",
    "TECH_ARCHERY",
    "TECH_IRRIGATION",
    "TECH_CURRENCY",           # Commercial Hub + Monopolies INDUSTRIES!
    "TECH_BRONZE_WORKING",
    "TECH_WHEEL",
    "TECH_MASONRY",
    "TECH_IRON_WORKING",
    "TECH_ENGINEERING",
    "TECH_APPRENTICESHIP",     # Industrial Zone + Mine +1 Prod!
    "TECH_MACHINERY",
    "TECH_EDUCATION",          # Universities / Alchemical Society!
    "TECH_STIRRUPS",
    "TECH_PRINTING",
    "TECH_BANKING",            # Banks / Owls Gilded Vault!
    "TECH_INDUSTRIALIZATION",  # Factories + Coal + Mine +1 Prod!
    "TECH_ECONOMICS",          # Stock Exchanges + Monopolies CORPORATIONS!
    "TECH_SCIENTIFIC_THEORY",
    "TECH_CHEMISTRY",          # Research Labs!
    "TECH_FLIGHT",
    "TECH_ROCKETRY",           # Spaceport!
    "TECH_SATELLITES",
    "TECH_ROBOTICS",
    "TECH_NANOTECHNOLOGY",
    "TECH_SMART_MATERIALS",
    "TECH_OFFWORLD_MISSION",
)

DEITY_CIVIC_PRIORITY: tuple[str, ...] = (
    "CIVIC_CODE_OF_LAWS",
    "CIVIC_CRAFTSMANSHIP",
    "CIVIC_FOREIGN_TRADE",
    "CIVIC_EARLY_EMPIRE",
    "CIVIC_STATE_WORKFORCE",
    "CIVIC_POLITICAL_PHILOSOPHY",  # Tier-1 Gov + Ancestral Hall!
    "CIVIC_MILITARY_TRADITION",
    "CIVIC_DEFENSIVE_TACTICS",
    "CIVIC_FEUDALISM",             # Serfdom (+2 Builder charges) SPIKE!
    "CIVIC_CIVIL_SERVICE",
    "CIVIC_GUILDS",
    "CIVIC_MEDIEVAL_FAIRES",
    "CIVIC_MERCANTILISM",
    "CIVIC_EXPLORATION",           # Merchant Republic!
    "CIVIC_ENLIGHTENMENT",         # Rationalism / Free Market!
    "CIVIC_URBANIZATION",
    "CIVIC_SUFFRAGE",              # Democracy (Wisselbanken/New Deal)!
    "CIVIC_CLASS_STRUGGLE",
    "CIVIC_SPACE_RACE",
    "CIVIC_GLOBALIZATION",         # International Space Agency (+5% Sci/Suzerain)!
)

# Priority order of districts to lock in when a 40%/25% discount is active.
DISCOUNT_LOCK_PRIORITY: tuple[str, ...] = (
    "DISTRICT_GOVERNMENT",
    "DISTRICT_CAMPUS",
    "DISTRICT_COMMERCIAL_HUB",
    "DISTRICT_INDUSTRIAL_ZONE",
    "DISTRICT_HARBOR",
    "DISTRICT_THEATER",
    "DISTRICT_HOLY_SITE",
)


@dataclass(frozen=True, slots=True)
class TechCivicChoice:
    action: Action
    trace: DecisionTrace


def city_specialty_district_slots(population: int) -> int:
    """Exact Civ 6 population-to-specialty-district cap: 1 at pop 1, 2 at pop 4, 3 at pop 7..."""
    return 1 + max(0, population - 1) // 3


def count_city_specialty_districts(city: CityState) -> int:
    cnt = 0
    for d in city.districts:
        if d in SPECIALTY_DISTRICTS or (
            d in UNIQUE_DISTRICT_TO_BASE and UNIQUE_DISTRICT_TO_BASE[d] in SPECIALTY_DISTRICTS
        ):
            cnt += 1
    return cnt


def _would_hurt_discount_ratio(state: GameState, unlocked_district: str | None) -> bool:
    """Return True if unlocking a new specialty district would drop B / (A + 1) below 1."""
    if unlocked_district is None:
        return False
    tr = state.empire.district_discount
    if tr.unlocked_specialty_types <= 0:
        return False
    # If we already have B >= A (discount active) or B == A - 1 (1 away from discount),
    # unlocking an extra non-urgent district hurts B/A!
    return tr.completed_specialty_total < (tr.unlocked_specialty_types + 1) and (
        tr.completed_specialty_total >= max(1, tr.unlocked_specialty_types - 1)
    )


def plan_tech_choice(
    state: GameState,
    profile: CivProfile,
    *,
    under_military_threat: bool = False,
) -> TechCivicChoice | None:
    """Pick optimal Tech honoring 60%/50%/0% Eureka stop rule and discount deferral."""
    techs = state.empire.techs
    stop_thresh = profile.eureka_stop_threshold
    cur = state.empire.current_tech

    def _needs_eureka_pause(tech_type: str) -> bool:
        item = techs.get(tech_type)
        if item is None or item.completed or item.boosted:
            return False
        if tech_type not in RELIABLE_EUREKA_TECHS:
            return False
        # Babylon (threshold=0.0): pause ANY reliable eureka tech once progress >= 5%!
        effective_thresh = max(0.05, stop_thresh - 0.01)
        return item.progress_ratio >= effective_thresh

    # If current tech is valid and does NOT need an eureka pause, keep it unless threat demands Archery.
    if (
        cur is not None
        and not _needs_eureka_pause(cur)
        and not (under_military_threat and cur != "TECH_ARCHERY" and not _is_done(techs, "TECH_ARCHERY"))
    ):
        cur_item = techs.get(cur)
        if cur_item is None or not cur_item.completed:
            return None

    # Score candidate uncompleted techs
    candidates: list[tuple[float, str, dict[str, float], str]] = []
    priority_list = list(SCIENCE_MONOPOLY_TECH_PRIORITY)
    if under_military_threat and "TECH_ARCHERY" in priority_list:
        priority_list.remove("TECH_ARCHERY")
        priority_list.insert(0, "TECH_ARCHERY")

    avail_techs = {k for k, v in techs.items() if v.can_research and not v.completed}
    enforce_avail_techs = bool(avail_techs - ({cur} if cur is not None and _needs_eureka_pause(cur) else set()))
    for rank_idx, t_name in enumerate(priority_list):
        item = techs.get(t_name)
        if item is not None and item.completed:
            continue
        if enforce_avail_techs and t_name not in avail_techs:
            continue

        base_pri = 100.0 - rank_idx * 2.5
        comps: dict[str, float] = {"spine_priority": round(base_pri, 2)}

        # Heavy penalty if this tech already hit the Eureka stop threshold!
        if _needs_eureka_pause(t_name):
            comps["eureka_stop_hold"] = -65.0
        elif item is not None and item.boosted:
            comps["already_boosted"] = 18.0

        # Protect 40% District Discount by deferring non-critical district unlocks
        unlocked_dist = TECH_UNLOCKS_SPECIALTY_DISTRICT.get(t_name)
        if (
            unlocked_dist not in {None, "DISTRICT_CAMPUS", "DISTRICT_COMMERCIAL_HUB", "DISTRICT_INDUSTRIAL_ZONE"}
            and _would_hurt_discount_ratio(state, unlocked_dist)
        ):
            comps["protect_40pct_discount"] = -30.0

        # Monopolies priority: boost Currency & Economics when we hold >=2 / >=3 luxury copies!
        if state.modes.monopolies_and_corporations:
            if t_name == "TECH_CURRENCY" and any(
                lx.owned_total >= 2 for lx in state.empire.monopolies.luxuries.values()
            ):
                comps["monopoly_industry_unlock"] = 16.0
            elif t_name == "TECH_ECONOMICS" and any(
                lx.owned_total >= 3 for lx in state.empire.monopolies.luxuries.values()
            ):
                comps["monopoly_corp_unlock"] = 18.0

        total = round(sum(comps.values()), 2)
        reason = f"{t_name} 연구 선택 (점수 {total:.1f}"
        if "eureka_stop_hold" in comps:
            reason += ", 유레카 대기"
        elif "already_boosted" in comps:
            reason += ", 부스트 완료 가속"
        if "monopoly_industry_unlock" in comps:
            reason += ", 독점 산업 시설 해금"
        reason += ")"
        candidates.append((total, t_name, comps, reason))

    if not candidates and avail_techs:
        fallback_t = sorted(avail_techs)[0]
        candidates.append((10.0, fallback_t, {"available_fallback": 10.0}, f"{fallback_t} 가용 기술 선택"))

    if not candidates:
        return None

    candidates.sort(key=lambda c: c[0], reverse=True)
    best_t = candidates[0][1]
    if best_t == cur:
        return None

    pv = [
        CandidateEval(
            action=SetTechAction(tech_type=t_name),
            score=sc,
            components=comps,
            rationale=rsn,
        )
        for sc, t_name, comps, rsn in candidates[:3]
    ]
    return TechCivicChoice(
        action=pv[0].action,
        trace=DecisionTrace(
            turn=state.turn,
            subsystem="TECH_EUREKA",
            subject=f"기술 연구 전환 (기존: {cur or '없음'})",
            chosen=pv[0],
            alternatives=tuple(pv[1:]),
        ),
    )


def plan_civic_choice(
    state: GameState,
    profile: CivProfile,
) -> TechCivicChoice | None:
    """Pick optimal Civic honoring 60%/50% Inspiration stop rule and Feudalism/PP rush."""
    civics = state.empire.civics
    stop_thresh = profile.inspiration_stop_threshold
    cur = state.empire.current_civic

    def _needs_insp_pause(civic_type: str) -> bool:
        item = civics.get(civic_type)
        if item is None or item.completed or item.boosted:
            return False
        if civic_type not in RELIABLE_INSPIRATION_CIVICS:
            return False
        return item.progress_ratio >= max(0.05, stop_thresh - 0.01)

    if cur is not None and not _needs_insp_pause(cur):
        cur_item = civics.get(cur)
        if cur_item is None or not cur_item.completed:
            return None

    avail_civics = {k for k, v in civics.items() if v.can_research and not v.completed}
    enforce_avail_civics = bool(avail_civics - ({cur} if cur is not None and _needs_insp_pause(cur) else set()))
    candidates: list[tuple[float, str, dict[str, float], str]] = []
    for rank_idx, c_name in enumerate(DEITY_CIVIC_PRIORITY):
        item = civics.get(c_name)
        if item is not None and item.completed:
            continue
        if enforce_avail_civics and c_name not in avail_civics:
            # Handle Firaxis's CIVIC_CRAFTMANSHIP typo cleanly
            alt = "CIVIC_CRAFTMANSHIP" if c_name == "CIVIC_CRAFTSMANSHIP" else None
            if alt is not None and alt in avail_civics:
                c_name = alt
                item = civics.get(c_name)
            else:
                continue
        base_pri = 100.0 - rank_idx * 3.0
        comps: dict[str, float] = {"civic_spine": round(base_pri, 2)}

        if _needs_insp_pause(c_name):
            comps["inspiration_stop_hold"] = -65.0
        elif item is not None and item.boosted:
            comps["already_boosted"] = 18.0

        unlocked_dist = CIVIC_UNLOCKS_SPECIALTY_DISTRICT.get(c_name)
        if (
            unlocked_dist not in {None, "DISTRICT_GOVERNMENT"}
            and _would_hurt_discount_ratio(state, unlocked_dist)
        ):
            comps["protect_40pct_discount"] = -25.0

        total = round(sum(comps.values()), 2)
        reason = f"{c_name} 사회제도 선택 (점수 {total:.1f})"
        candidates.append((total, c_name, comps, reason))

    if not candidates and avail_civics:
        fallback_c = sorted(avail_civics)[0]
        candidates.append((10.0, fallback_c, {"available_fallback": 10.0}, f"{fallback_c} 가용 사회제도 선택"))

    if not candidates:
        return None

    candidates.sort(key=lambda c: c[0], reverse=True)
    best_c = candidates[0][1]
    if best_c == cur:
        return None

    pv = [
        CandidateEval(
            action=SetCivicAction(civic_type=c_name),
            score=sc,
            components=comps,
            rationale=rsn,
        )
        for sc, c_name, comps, rsn in candidates[:3]
    ]
    return TechCivicChoice(
        action=pv[0].action,
        trace=DecisionTrace(
            turn=state.turn,
            subsystem="CIVIC_INSPIRATION",
            subject=f"사회제도 전환 (기존: {cur or '없음'})",
            chosen=pv[0],
            alternatives=tuple(pv[1:]),
        ),
    )


_DISTRICT_REQ_TECH: dict[str, str] = {v: k for k, v in TECH_UNLOCKS_SPECIALTY_DISTRICT.items()}
_DISTRICT_REQ_CIVIC: dict[str, str] = {v: k for k, v in CIVIC_UNLOCKS_SPECIALTY_DISTRICT.items()}


def _is_district_unlocked(state: GameState, district_type: str) -> bool:
    req_tech = _DISTRICT_REQ_TECH.get(district_type)
    if req_tech is not None:
        return _is_done(state.empire.techs, req_tech)
    req_civic = _DISTRICT_REQ_CIVIC.get(district_type)
    if req_civic is not None:
        return _is_done(state.empire.civics, req_civic)
    return True


def plan_district_discount_lock_ins(
    state: GameState,
    profile: CivProfile,
) -> tuple[list[Action], list[DecisionTrace]]:
    """Lock in 40%/25% discounted districts immediately in the LOWEST-production eligible cities."""
    tracker = state.empire.district_discount
    actions: list[Action] = []
    traces: list[DecisionTrace] = []
    used_cities: set[int] = set()

    # Approximate tech/civic tree progression for production savings estimate
    tech_pct = sum(1 for v in state.empire.techs.values() if v.completed) / 70.0
    civic_pct = sum(1 for v in state.empire.civics.values() if v.completed) / 60.0
    tree_pct = max(tech_pct, civic_pct)

    for dist_type in DISCOUNT_LOCK_PRIORITY:
        if not _is_district_unlocked(state, dist_type):
            continue
        disc = evaluate_district_discount(tracker, dist_type)
        if not disc.is_discounted or disc.remaining_discounted_slots <= 0:
            continue
        if dist_type == "DISTRICT_HOLY_SITE" and profile.district_rules.forbid_holy_site:
            continue

        # Find eligible cities with free pop slot & not already building/owning `dist_type`,
        # sorted by LOWEST production per turn FIRST (maximum turns saved!).
        eligible = [
            c
            for c in state.my_cities
            if c.city_id not in used_cities
            and dist_type not in c.districts
            and count_city_specialty_districts(c) < city_specialty_district_slots(c.population)
        ]
        if not eligible:
            continue
        eligible.sort(key=lambda c: (c.yields.production, c.population, c.city_id))

        slots_to_lock = min(disc.remaining_discounted_slots, len(eligible))
        for city in eligible[:slots_to_lock]:
            cluster_plan = plan_district_cluster([city], [(city.city_id, dist_type)], state, profile)
            if not cluster_plan.placements:
                continue
            placement = cluster_plan.placements[0]
            full_cost = district_scaled_cost(54.0, tree_pct, discount_rate=0.0)
            disc_cost = district_scaled_cost(54.0, tree_pct, discount_rate=disc.discount_rate)
            saved_prod = round(full_cost - disc_cost, 1)

            act = CitySetProductionAction(
                city_id=city.city_id,
                item_kind="DISTRICT",
                item_type=dist_type,
                target=placement.coord,
            )
            actions.append(act)
            used_cities.add(city.city_id)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="DISTRICT_DISCOUNT",
                    subject=f"City: {city.name} (생산 {city.yields.production:.1f}/턴)",
                    chosen=CandidateEval(
                        action=act,
                        score=round(saved_prod + placement.adjacency_bonus * 8.0, 2),
                        components={
                            "saved_production": saved_prod,
                            "discount_pct": round(disc.discount_rate * 100.0, 1),
                            "adjacency_bonus": placement.adjacency_bonus,
                        },
                        rationale=(
                            f"구획 {int(disc.discount_rate * 100)}% 할인 즉시 고정(Lock-in): "
                            f"{dist_type}@({placement.coord.x},{placement.coord.y}) "
                            f"[인접 +{placement.adjacency_bonus:.0f}, 생산력 {saved_prod:.0f} 절감]"
                        ),
                    ),
                )
            )

    return actions, traces


def _is_done(items: Mapping[str, TechCivicItemProgress], key: str) -> bool:
    item = items.get(key)
    return item is not None and item.completed
