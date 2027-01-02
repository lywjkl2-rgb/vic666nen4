"""Deterministic 15-type Civilization VI turn-blocker and popup auto-resolver.

Prevents the bot from ever hanging on `UI.CanEndTurn() == false` by mapping every
known Civ 6 Gathering Storm (incl. Secret Societies & Monopolies) blocker to a
strictly UI-legal fallback Action.
"""

from __future__ import annotations

from vic6.bridge.live_bridge import BlockerProbeResult, TurnBlocker
from vic6.domain.actions import (
    Action,
    AppointGovernorAction,
    ChangeGovernmentAction,
    ChooseDedicationAction,
    ChoosePantheonAction,
    CityCaptureDecisionAction,
    CitySetProductionAction,
    DismissPopupAction,
    JoinSecretSocietyAction,
    SetCivicAction,
    SetPoliciesAction,
    SetTechAction,
    UnitFortifyAction,
    UnitFoundCityAction,
    UnitHealAction,
    UnitSkipAction,
)
from vic6.domain.state import GameState
from vic6.economy.policies_and_trade import optimize_policy_cards
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import rank_secret_societies

# Ordered Deity Science + Monopolies baseline tech fallback spine.
_DEFAULT_TECH_SPINE: tuple[str, ...] = (
    "TECH_ANIMAL_HUSBANDRY",
    "TECH_MINING",
    "TECH_POTTERY",
    "TECH_ARCHERY",
    "TECH_WRITING",
    "TECH_BRONZE_WORKING",
    "TECH_IRRIGATION",
    "TECH_MASONRY",
    "TECH_CURRENCY",
    "TECH_HORSEBACK_RIDING",
    "TECH_IRON_WORKING",
    "TECH_APPRENTICESHIP",
    "TECH_ENGINEERING",
    "TECH_EDUCATION",
    "TECH_INDUSTRIALIZATION",
    "TECH_ECONOMICS",
    "TECH_CHEMISTRY",
    "TECH_ROCKETRY",
    "TECH_SATELLITES",
    "TECH_ROBOTICS",
    "TECH_NANOTECHNOLOGY",
    "TECH_SMART_MATERIALS",
    "TECH_OFFWORLD_MISSION",
)

# Ordered Deity Civic fallback spine.
_DEFAULT_CIVIC_SPINE: tuple[str, ...] = (
    "CIVIC_CODE_OF_LAWS",
    "CIVIC_CRAFTSMANSHIP",
    "CIVIC_CRAFTMANSHIP",
    "CIVIC_FOREIGN_TRADE",
    "CIVIC_EARLY_EMPIRE",
    "CIVIC_STATE_WORKFORCE",
    "CIVIC_POLITICAL_PHILOSOPHY",
    "CIVIC_DRAMA_POETRY",
    "CIVIC_GAMES_RECREATION",
    "CIVIC_DEFENSIVE_TACTICS",
    "CIVIC_FEUDALISM",
    "CIVIC_CIVIL_SERVICE",
    "CIVIC_GUILDS",
    "CIVIC_MERCANTILISM",
    "CIVIC_ENLIGHTENMENT",
    "CIVIC_GLOBALIZATION",
)


def _next_uncompleted(
    spine: tuple[str, ...],
    completed: set[str],
    available: set[str] | None = None,
) -> str:
    if available:
        for item in spine:
            if item in available and item not in completed:
                return item
        for item in sorted(available):
            if item not in completed:
                return item
    for item in spine:
        if item not in completed:
            return item
    return spine[-1]


def resolve_single_blocker(
    blocker: TurnBlocker,
    state: GameState,
    profile: CivProfile,
) -> Action | None:
    """Map one active Civ 6 TurnBlocker into a legal resolving Action."""
    btype = blocker.blocker_type.upper()

    # 1. Choose Technology
    if "CHOOSE_TECH" in btype or "BLOCKING_RESEARCH" in btype:
        done = {k for k, v in state.empire.techs.items() if v.completed}
        avail = {k for k, v in state.empire.techs.items() if v.can_research and not v.completed}
        return SetTechAction(tech_type=_next_uncompleted(_DEFAULT_TECH_SPINE, done, avail or None))

    # 2. Fill Open Policy Slots (e.g. right after Code of Laws or Gov change!)
    if "FILL_CIVIC_SLOT" in btype or "POLICY" in btype:
        pol_act, _ = optimize_policy_cards(state, profile)
        if pol_act is not None:
            return pol_act
        return SetPoliciesAction(policies=state.empire.unlocked_policies[:6])

    # 3. Choose Civic
    if "CHOOSE_CIVIC" in btype or "BLOCKING_CIVIC" in btype:
        done = {k for k, v in state.empire.civics.items() if v.completed}
        avail = {k for k, v in state.empire.civics.items() if v.can_research and not v.completed}
        return SetCivicAction(civic_type=_next_uncompleted(_DEFAULT_CIVIC_SPINE, done, avail or None))

    # 3. Choose City Production
    if "CHOOSE_PRODUCTION" in btype or "CHOOSE_CITY_PRODUCTION" in btype:
        city_id = blocker.entity_id
        if city_id <= 0 and state.my_cities:
            idle = [c for c in state.my_cities if not c.current_production]
            city_id = idle[0].city_id if idle else state.my_cities[0].city_id
        # Adaptive early survival vs growth default
        if state.turn <= 12 and len(state.my_units) <= 2:
            return CitySetProductionAction(
                city_id=city_id, item_kind="UNIT", item_type="UNIT_SCOUT"
            )
        if state.turn <= 30 and state.my_military_strength < 65:
            return CitySetProductionAction(
                city_id=city_id, item_kind="UNIT", item_type="UNIT_SLINGER"
            )
        if len(state.my_cities) < 4 and state.turn >= 18:
            return CitySetProductionAction(
                city_id=city_id, item_kind="UNIT", item_type="UNIT_SETTLER"
            )
        return CitySetProductionAction(
            city_id=city_id, item_kind="BUILDING", item_type="BUILDING_MONUMENT"
        )

    # 4. Unit Needs Orders
    if "UNIT_NEEDS_ORDERS" in btype or "COMMAND_UNITS" in btype:
        unit = next((u for u in state.my_units if u.unit_id == blocker.entity_id), None)
        if unit is None:
            movable = [u for u in state.my_units if u.moves_remaining > 0]
            unit = movable[0] if movable else None
        if unit is None:
            return None
        # Turn 1 Settler on land (not Kupe ocean start) -> settle immediately to avoid stalling
        if (
            unit.unit_type == "UNIT_SETTLER"
            and len(state.my_cities) == 0
            and not profile.settle_modifiers.starts_in_ocean
        ):
            return UnitFoundCityAction(unit_id=unit.unit_id)
        if not unit.is_civilian and unit.hp < 75:
            return UnitHealAction(unit_id=unit.unit_id)
        if not unit.is_civilian:
            return UnitFortifyAction(unit_id=unit.unit_id)
        return UnitSkipAction(unit_id=unit.unit_id)

    # 5. Choose Pantheon
    if "PANTHEON" in btype:
        if profile.settle_modifiers.tundra_bonus >= 0.8:
            return ChoosePantheonAction(belief_type="BELIEF_DANCE_OF_THE_AURORA")
        if profile.settle_modifiers.desert_bonus >= 0.8:
            return ChoosePantheonAction(belief_type="BELIEF_DESERT_FOLKLORE")
        return ChoosePantheonAction(belief_type="BELIEF_RELIGIOUS_SETTLEMENTS")

    # 6. City Capture Keep/Raze
    if "RAZE_CITY" in btype or "CITY_CAPTURE" in btype:
        return CityCaptureDecisionAction(city_id=max(1, blocker.entity_id), decision="KEEP")

    # 7. Era Dedication / Commemoration
    if "COMMEMORATION" in btype or "DEDICATION" in btype:
        if state.empire.faith_per_turn >= 15.0 or state.empire.faith >= 200.0:
            return ChooseDedicationAction(commemoration_type="COMMEMORATION_INFRASTRUCTURE")
        return ChooseDedicationAction(commemoration_type="COMMEMORATION_SCIENTIFIC")

    # 8. Governor Appointment / Secret Society Discovery
    if "GOVERNOR" in btype or "SECRETSOCIETY" in btype:
        ss = state.empire.secret_societies
        if state.modes.secret_societies and ss.enabled and ss.joined is None and ss.discovered:
            ranked = rank_secret_societies(state, profile)
            if ranked[0].society in ss.discovered:
                return JoinSecretSocietyAction(society=ranked[0].society)
        cap_id = next((c.city_id for c in state.my_cities if c.is_capital), None)
        return AppointGovernorAction(governor_type="GOVERNOR_THE_EDUCATOR", city_id=cap_id)

    # 9. Change Government
    if "GOVERNMENT" in btype:
        return ChangeGovernmentAction(government_type="GOVERNMENT_CLASSICAL_REPUBLIC")

    # 10-15. Blocking Notifications / Diplomacy Sessions / World Congress / Popups
    if blocker.source == "NOTIF" and blocker.entity_id >= 0:
        return DismissPopupAction(popup_name=str(blocker.entity_id))

    return DismissPopupAction(popup_name=btype)


def plan_blocker_resolutions(
    probe: BlockerProbeResult,
    state: GameState,
    profile: CivProfile,
) -> list[Action]:
    """Produce an ordered deduplicated batch of Actions to clear all active end-turn blockers."""
    if probe.can_end_turn and not probe.blockers:
        return []

    actions: list[Action] = []
    seen_keys: set[tuple[str, int]] = set()
    for blocker in probe.blockers:
        if not blocker.is_end_turn_blocking:
            continue
        key = (blocker.blocker_type, blocker.entity_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        act = resolve_single_blocker(blocker, state, profile)
        if act is not None:
            actions.append(act)
    return actions
