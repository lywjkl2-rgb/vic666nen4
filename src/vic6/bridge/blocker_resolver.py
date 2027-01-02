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
    PromoteGovernorAction,
    RecruitGreatPersonAction,
    SendEnvoyAction,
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

    # 0. Locking Cinematic Popups (WonderBuilt/NaturalWonder/NaturalDisaster/ProjectBuilt/RockBandMovie)
    if blocker.source == "STATE_BLOCKER" and btype == "CINEMATIC_POPUP":
        return DismissPopupAction(popup_name=f"CINEMATIC_POPUP:{blocker.message}")

    # 0B. Open AI Diplomacy Session (Leader screen / incoming deal / promise) — MUST close first!
    if blocker.source == "STATE_BLOCKER" and btype == "DIPLOMACY_SESSION":
        other_id = blocker.message.strip() if blocker.message.strip().lstrip("-").isdigit() else "-1"
        return DismissPopupAction(popup_name=f"DIPLO_SESSION:{blocker.entity_id}:{other_id}")

    # 0C. World Congress (Results notification, Special Session Look, or Active Voting Session)
    if "WORLD_CONGRESS_RESULTS" in btype:
        nid = blocker.entity_id if (blocker.source == "NOTIF" and blocker.entity_id > 0) else 0
        return DismissPopupAction(popup_name=f"WORLD_CONGRESS_RESULTS:{nid}")
    if "WORLD_CONGRESS_LOOK" in btype:
        return DismissPopupAction(popup_name="WORLD_CONGRESS_LOOK")
    if "WORLD_CONGRESS" in btype:
        return DismissPopupAction(popup_name="WORLD_CONGRESS_SESSION")

    # 1. Era Dedication / Commemoration (Classical/Medieval/etc. — Normal/Golden/Dark/Heroic Age)
    if "COMMEMORATION" in btype or "DEDICATION" in btype:
        if state.empire.faith_per_turn >= 12.0 or state.empire.faith >= 140.0:
            return ChooseDedicationAction(commemoration_type="COMMEMORATION_INFRASTRUCTURE")
        return ChooseDedicationAction(commemoration_type="COMMEMORATION_SCIENTIFIC")

    # 2. Choose Technology
    if "CHOOSE_TECH" in btype or "BLOCKING_RESEARCH" in btype or "RESEARCH" in btype:
        done = {k for k, v in state.empire.techs.items() if v.completed}
        avail = {k for k, v in state.empire.techs.items() if v.can_research and not v.completed}
        return SetTechAction(tech_type=_next_uncompleted(_DEFAULT_TECH_SPINE, done, avail or None))

    # 3. Fill Open Policy Slots (e.g. right after Code of Laws or Gov change!)
    if "FILL_CIVIC_SLOT" in btype or "POLICY" in btype:
        pol_act, _ = optimize_policy_cards(state, profile)
        if pol_act is not None:
            return pol_act
        return SetPoliciesAction(policies=state.empire.unlocked_policies[:6])

    # 4. Choose Civic
    if "CHOOSE_CIVIC" in btype or "BLOCKING_CIVIC" in btype:
        done = {k for k, v in state.empire.civics.items() if v.completed}
        avail = {k for k, v in state.empire.civics.items() if v.can_research and not v.completed}
        return SetCivicAction(civic_type=_next_uncompleted(_DEFAULT_CIVIC_SPINE, done, avail or None))

    # 5. Choose City Production (matches CHOOSE_PRODUCTION, CHOOSE_CITY_PRODUCTION, ENDTURN_BLOCKING_PRODUCTION)
    if "PRODUCTION" in btype:
        # Only CHOOSE_PRODUCTION STATE_BLOCKER carries an actual city_id; NOTIF carries a notification ID!
        city_id = (
            blocker.entity_id
            if (blocker.source == "STATE_BLOCKER" and btype == "CHOOSE_PRODUCTION" and blocker.entity_id > 0)
            else 0
        )
        if city_id <= 0 and state.my_cities:
            idle = [c for c in state.my_cities if not c.current_production]
            city_id = idle[0].city_id if idle else state.my_cities[0].city_id
        archery_done = (
            "TECH_ARCHERY" in state.empire.techs and state.empire.techs["TECH_ARCHERY"].completed
        )
        st = state.standard_turn
        # Adaptive early survival vs growth default (CitySetProductionAction also has Lua legal fallback!)
        if st <= 12 and len(state.my_units) <= 2:
            return CitySetProductionAction(
                city_id=city_id, item_kind="UNIT", item_type="UNIT_SCOUT"
            )
        if st <= 30 and state.my_military_strength < 65:
            return CitySetProductionAction(
                city_id=city_id,
                item_kind="UNIT",
                item_type="UNIT_ARCHER" if archery_done else "UNIT_SLINGER",
            )
        has_settler = any(u.unit_type == "UNIT_SETTLER" for u in state.my_units)
        if len(state.my_cities) < 4 and st >= 18 and not has_settler:
            return CitySetProductionAction(
                city_id=city_id, item_kind="UNIT", item_type="UNIT_SETTLER"
            )
        return CitySetProductionAction(
            city_id=city_id, item_kind="BUILDING", item_type="BUILDING_MONUMENT"
        )

    # 5B. Stacked Units (Civ 6 forbids fortify/skip on stacked units — MUST move one off the shared tile!)
    if "STACKED_UNITS" in btype:
        return DismissPopupAction(popup_name="UNSTACK_UNITS")

    # 6. Unit Needs Orders
    if (
        "UNIT_NEEDS_ORDERS" in btype
        or "COMMAND_UNITS" in btype
        or "BLOCKING_UNITS" in btype
    ):
        unit = next((u for u in state.my_units if u.unit_id == blocker.entity_id), None)
        if unit is None:
            movable = [u for u in state.my_units if u.moves_remaining > 0]
            unit = movable[0] if movable else None
        if unit is None:
            return DismissPopupAction(popup_name="SKIP_ALL_UNITS")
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

    # 7. Choose Pantheon
    if "PANTHEON" in btype:
        if profile.settle_modifiers.tundra_bonus >= 0.8:
            return ChoosePantheonAction(belief_type="BELIEF_DANCE_OF_THE_AURORA")
        if profile.settle_modifiers.desert_bonus >= 0.8:
            return ChoosePantheonAction(belief_type="BELIEF_DESERT_FOLKLORE")
        return ChoosePantheonAction(belief_type="BELIEF_RELIGIOUS_SETTLEMENTS")

    # 7B. Found Religion / Choose Belief
    if "BLOCKING_RELIGION" in btype or btype.endswith("_RELIGION"):
        return DismissPopupAction(popup_name="FOUND_RELIGION")
    if "BLOCKING_BELIEF" in btype or btype.endswith("_BELIEF"):
        return DismissPopupAction(popup_name="ADD_BELIEF")

    # 8. Send Envoy (ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN — Lua auto-falls back if id=0!)
    if "INFLUENCE_TOKEN" in btype or "ENVOY" in btype:
        peaceful_cs = [
            p
            for p in state.players
            if p.is_city_state and p.is_alive and p.is_met and not p.at_war
        ]
        cs_id = peaceful_cs[0].player_id if peaceful_cs else 0
        return SendEnvoyAction(city_state_player_id=cs_id, count=1)

    # 9. Claim Great Person (ENDTURN_BLOCKING_CLAIM_GREAT_PERSON)
    if "GREAT_PERSON" in btype:
        return RecruitGreatPersonAction(great_person_id=max(0, blocker.entity_id))

    # 9B. Spy Escape Route / Dragnet Priority & Choose Artifact
    if "SPY_CHOOSE" in btype or "ESCAPE_ROUTE" in btype or "DRAGNET" in btype:
        return DismissPopupAction(popup_name="SPY_ESCAPE")
    if "ARTIFACT" in btype:
        return DismissPopupAction(popup_name="CHOOSE_ARTIFACT")

    # 10. City Capture Keep/Raze / Disloyal City
    if "RAZE_CITY" in btype or "CITY_CAPTURE" in btype or "DISLOYAL_CITY" in btype:
        city_id = blocker.entity_id if blocker.entity_id > 0 else 0
        return CityCaptureDecisionAction(city_id=city_id, decision="KEEP")

    # 11. Governor Promotion
    if "GOVERNOR_PROMOTION" in btype:
        return PromoteGovernorAction(
            governor_type="GOVERNOR_THE_EDUCATOR",
            promotion_type="GOVERNOR_PROMOTION_EDUCATOR_CONNOISSEUR",
        )

    # 12. Governor Appointment / Opportunity / Idle / Secret Society Discovery
    if "GOVERNOR" in btype or "SECRETSOCIETY" in btype:
        ss = state.empire.secret_societies
        if state.modes.secret_societies and ss.enabled and ss.joined is None and ss.discovered:
            ranked = rank_secret_societies(state, profile)
            if ranked[0].society in ss.discovered:
                return JoinSecretSocietyAction(society=ranked[0].society)
        cap_id = next((c.city_id for c in state.my_cities if c.is_capital), None)
        if cap_id is None and state.my_cities:
            cap_id = state.my_cities[0].city_id
        return AppointGovernorAction(governor_type="GOVERNOR_THE_EDUCATOR", city_id=cap_id)

    # 13. Consider / Change Government (upgrades if a higher tier is unlocked; ALWAYS sets SetGovernmentChangeConsidered(true)!)
    if "GOVERNMENT" in btype:
        cur_gov = state.empire.current_government
        if cur_gov == "GOVERNMENT_CHIEFDOM":
            target_gov = "GOVERNMENT_CLASSICAL_REPUBLIC"
        elif cur_gov in (
            "GOVERNMENT_CLASSICAL_REPUBLIC",
            "GOVERNMENT_OLIGARCHY",
            "GOVERNMENT_AUTOCRACY",
        ):
            target_gov = "GOVERNMENT_MERCHANT_REPUBLIC"
        elif cur_gov in (
            "GOVERNMENT_MERCHANT_REPUBLIC",
            "GOVERNMENT_MONARCHY",
            "GOVERNMENT_THEOCRACY",
        ):
            target_gov = "GOVERNMENT_DEMOCRACY"
        else:
            target_gov = "GOVERNMENT_SYNTHETIC_TECHNOCRACY"
        return ChangeGovernmentAction(government_type=target_gov)

    # 13B. World Crisis / Emergency Needs Attention
    if "EMERGENCY" in btype or "CRISIS" in btype:
        return DismissPopupAction(popup_name="WORLD_CRISIS")

    # 14-26. Blocking Notifications / Generic Popups
    if blocker.source == "NOTIF" and blocker.entity_id >= 0:
        return DismissPopupAction(popup_name=str(blocker.entity_id))

    return DismissPopupAction(popup_name=btype)


def _blocker_priority(blocker: TurnBlocker) -> int:
    btype = blocker.blocker_type.upper()
    if "CINEMATIC_POPUP" in btype:
        return 0
    if "DIPLOMACY_SESSION" in btype:
        return 1
    if "WORLD_CONGRESS" in btype:
        return 2
    if "COMMEMORATION" in btype or "DEDICATION" in btype:
        return 3
    if "GOVERNMENT" in btype:
        return 4
    if "FILL_CIVIC_SLOT" in btype or "POLICY" in btype:
        return 5
    if "TECH" in btype or "RESEARCH" in btype or "CIVIC" in btype:
        return 6
    if btype == "CHOOSE_PRODUCTION":
        return 7
    if "PRODUCTION" in btype:
        return 8
    return 9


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
    seen_prod_cities: set[int] = set()
    ordered_blockers = sorted(probe.blockers, key=_blocker_priority)
    for blocker in ordered_blockers:
        if not blocker.is_end_turn_blocking:
            continue
        key = (blocker.blocker_type, blocker.entity_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        act = resolve_single_blocker(blocker, state, profile)
        if act is not None:
            # Never emit duplicate CitySetProductionAction for the same city in one batch frame
            # (e.g. CHOOSE_PRODUCTION + ENDTURN_BLOCKING_PRODUCTION + NOTIFICATION_CHOOSE_CITY_PRODUCTION).
            if isinstance(act, CitySetProductionAction):
                if act.city_id in seen_prod_cities or (act.city_id == 0 and seen_prod_cities):
                    continue
                seen_prod_cities.add(act.city_id)
            actions.append(act)
    return actions
