"""Typed legal Civilization VI player actions (UI-legal InGame operations only)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import SecretSocietyType


class _BaseAction(BaseModel):
    model_config = ConfigDict(frozen=True)


class UnitMoveAction(_BaseAction):
    kind: Literal["unit_move"] = "unit_move"
    unit_id: int
    target: HexCoord


class UnitAttackAction(_BaseAction):
    kind: Literal["unit_attack"] = "unit_attack"
    unit_id: int
    target: HexCoord


class UnitRangedAttackAction(_BaseAction):
    kind: Literal["unit_ranged_attack"] = "unit_ranged_attack"
    unit_id: int
    target: HexCoord


class UnitFortifyAction(_BaseAction):
    kind: Literal["unit_fortify"] = "unit_fortify"
    unit_id: int


class UnitHealAction(_BaseAction):
    kind: Literal["unit_heal"] = "unit_heal"
    unit_id: int


class UnitSkipAction(_BaseAction):
    kind: Literal["unit_skip"] = "unit_skip"
    unit_id: int


class UnitFoundCityAction(_BaseAction):
    kind: Literal["unit_found_city"] = "unit_found_city"
    unit_id: int


class UnitBuildImprovementAction(_BaseAction):
    kind: Literal["unit_build_improvement"] = "unit_build_improvement"
    unit_id: int
    improvement_type: str  # Also covers IMPROVEMENT_INDUSTRY / CORPORATION / VAMPIRE_CASTLE


class UnitHarvestAction(_BaseAction):
    kind: Literal["unit_harvest"] = "unit_harvest"
    unit_id: int


class UnitPromoteAction(_BaseAction):
    kind: Literal["unit_promote"] = "unit_promote"
    unit_id: int
    promotion_type: str


class UnitUpgradeAction(_BaseAction):
    kind: Literal["unit_upgrade"] = "unit_upgrade"
    unit_id: int


class UnitPillageAction(_BaseAction):
    kind: Literal["unit_pillage"] = "unit_pillage"
    unit_id: int


class UnitRushProjectAction(_BaseAction):
    """Spend 1 Builder charge on a Spaceport via Royal Society (+2% space project)."""

    kind: Literal["unit_rush_project"] = "unit_rush_project"
    unit_id: int


class AssignSpyMissionAction(_BaseAction):
    """Assign a Spy to counterspy or execute an offensive espionage mission."""

    kind: Literal["assign_spy_mission"] = "assign_spy_mission"
    unit_id: int
    mission_type: str  # e.g. SPY_COUNTERSPY, SPY_DISRUPT_ROCKETRY, SPY_STEAL_TECH_BOOST, SPY_SIPHON_FUNDS
    target_coord: HexCoord
    target_player_id: int | None = None


class CitySetProductionAction(_BaseAction):
    kind: Literal["city_set_production"] = "city_set_production"
    city_id: int
    item_kind: Literal["UNIT", "BUILDING", "DISTRICT", "PROJECT"]
    item_type: str
    target: HexCoord | None = None  # Required for DISTRICT or WONDER


class CityPurchaseAction(_BaseAction):
    kind: Literal["city_purchase"] = "city_purchase"
    city_id: int
    currency: Literal["YIELD_GOLD", "YIELD_FAITH"]
    item_kind: Literal["UNIT", "BUILDING", "DISTRICT"]
    item_type: str
    target: HexCoord | None = None


class CityPurchaseTileAction(_BaseAction):
    kind: Literal["city_purchase_tile"] = "city_purchase_tile"
    city_id: int
    target: HexCoord


class CityRangedAttackAction(_BaseAction):
    kind: Literal["city_ranged_attack"] = "city_ranged_attack"
    city_id: int
    target: HexCoord


class CityCaptureDecisionAction(_BaseAction):
    kind: Literal["city_capture_decision"] = "city_capture_decision"
    city_id: int
    decision: Literal["KEEP", "RAZE", "LIBERATE_FOUNDER", "LIBERATE_PREVIOUS", "REJECT"]


class SetTechAction(_BaseAction):
    kind: Literal["set_tech"] = "set_tech"
    tech_type: str


class SetCivicAction(_BaseAction):
    kind: Literal["set_civic"] = "set_civic"
    civic_type: str


class SetPoliciesAction(_BaseAction):
    kind: Literal["set_policies"] = "set_policies"
    policies: tuple[str, ...]


class ChangeGovernmentAction(_BaseAction):
    kind: Literal["change_government"] = "change_government"
    government_type: str


class AppointGovernorAction(_BaseAction):
    kind: Literal["appoint_governor"] = "appoint_governor"
    governor_type: str
    city_id: int | None = None


class JoinSecretSocietyAction(_BaseAction):
    kind: Literal["join_secret_society"] = "join_secret_society"
    society: SecretSocietyType


class PromoteGovernorAction(_BaseAction):
    kind: Literal["promote_governor"] = "promote_governor"
    governor_type: str
    promotion_type: str


class SendDelegationAction(_BaseAction):
    kind: Literal["send_delegation"] = "send_delegation"
    target_player_id: int


class SendEnvoyAction(_BaseAction):
    kind: Literal["send_envoy"] = "send_envoy"
    city_state_player_id: int
    count: int = 1


class ProposeDealAction(_BaseAction):
    kind: Literal["propose_deal"] = "propose_deal"
    target_player_id: int
    offer_items: tuple[str, ...] = ()
    request_items: tuple[str, ...] = ()


class DeclareWarAction(_BaseAction):
    kind: Literal["declare_war"] = "declare_war"
    target_player_id: int
    war_type: str = "SURPRISE_WAR"


class MakePeaceAction(_BaseAction):
    kind: Literal["make_peace"] = "make_peace"
    target_player_id: int


class ChoosePantheonAction(_BaseAction):
    kind: Literal["choose_pantheon"] = "choose_pantheon"
    belief_type: str


class ChooseDedicationAction(_BaseAction):
    kind: Literal["choose_dedication"] = "choose_dedication"
    commemoration_type: str


class RecruitGreatPersonAction(_BaseAction):
    kind: Literal["recruit_great_person"] = "recruit_great_person"
    great_person_id: int
    pass_instead: bool = False


class DismissPopupAction(_BaseAction):
    kind: Literal["dismiss_popup"] = "dismiss_popup"
    popup_name: str


class EndTurnAction(_BaseAction):
    kind: Literal["end_turn"] = "end_turn"


Action = Annotated[
    UnitMoveAction
    | UnitAttackAction
    | UnitRangedAttackAction
    | UnitFortifyAction
    | UnitHealAction
    | UnitSkipAction
    | UnitFoundCityAction
    | UnitBuildImprovementAction
    | UnitHarvestAction
    | UnitPromoteAction
    | UnitUpgradeAction
    | UnitPillageAction
    | UnitRushProjectAction
    | AssignSpyMissionAction
    | CitySetProductionAction
    | CityPurchaseAction
    | CityPurchaseTileAction
    | CityRangedAttackAction
    | CityCaptureDecisionAction
    | SetTechAction
    | SetCivicAction
    | SetPoliciesAction
    | ChangeGovernmentAction
    | AppointGovernorAction
    | JoinSecretSocietyAction
    | PromoteGovernorAction
    | SendDelegationAction
    | SendEnvoyAction
    | ProposeDealAction
    | DeclareWarAction
    | MakePeaceAction
    | ChoosePantheonAction
    | ChooseDedicationAction
    | RecruitGreatPersonAction
    | DismissPopupAction
    | EndTurnAction,
    Field(discriminator="kind"),
]


class ActionResult(BaseModel):
    """Structured result returned by any ActionExecutor."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    action_kind: str
    message: str = ""
    state_changed: bool = True
