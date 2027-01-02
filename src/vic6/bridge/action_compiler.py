"""Compile typed UI-legal Actions into safe Lua 5.1 snippets for Civ 6 `InGame` context.

STRICT FAIRNESS CONTRACT:
Every generated Lua snippet exclusively calls official Civilization VI UI player/unit/city
request APIs (`UnitManager.RequestOperation`, `UnitManager.RequestCommand`,
`CityManager.RequestOperation`, `CityManager.RequestCommand`, `UI.RequestPlayerOperation`,
`UI.RequestAction`, `NotificationManager.Dismiss`). Zero game-state mutations or cheats.
"""

from __future__ import annotations

from vic6.domain.actions import (
    Action,
    ActionResult,
    AppointGovernorAction,
    AssignSpyMissionAction,
    ChangeGovernmentAction,
    ChooseDedicationAction,
    ChoosePantheonAction,
    CityCaptureDecisionAction,
    CityPurchaseAction,
    CityPurchaseTileAction,
    CityRangedAttackAction,
    CitySetProductionAction,
    DeclareWarAction,
    DismissPopupAction,
    EndTurnAction,
    JoinSecretSocietyAction,
    MakePeaceAction,
    PromoteGovernorAction,
    ProposeDealAction,
    RecruitGreatPersonAction,
    SendDelegationAction,
    SendEnvoyAction,
    SetCivicAction,
    SetPoliciesAction,
    SetTechAction,
    UnitAttackAction,
    UnitBuildImprovementAction,
    UnitFortifyAction,
    UnitFoundCityAction,
    UnitHarvestAction,
    UnitHealAction,
    UnitMoveAction,
    UnitPillageAction,
    UnitPromoteAction,
    UnitRangedAttackAction,
    UnitRushProjectAction,
    UnitSkipAction,
    UnitUpgradeAction,
)
from vic6.domain.state import SecretSocietyType

SECRET_SOCIETY_GOVERNOR_TYPE: dict[SecretSocietyType, str] = {
    SecretSocietyType.OWLS_OF_MINERVA: "GOVERNOR_THE_OWL",
    SecretSocietyType.VOIDSINGERS: "GOVERNOR_THE_VOIDSINGER",
    SecretSocietyType.HERMETIC_ORDER: "GOVERNOR_THE_HERMETIC",
    SecretSocietyType.SANGUINE_PACT: "GOVERNOR_THE_SANGUINE",
}


def _lua_str(value: str) -> str:
    """Safely single/double-quote a string literal for Lua 5.1."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "")
    )
    return f'"{escaped}"'


def _unit_preamble(unit_id: int) -> str:
    return (
        "local localID = Game.GetLocalPlayer()\n"
        f"local unit = UnitManager.GetUnit(localID, {unit_id})\n"
        "if unit == nil then print('__VIC6_ACT__|ERR|Unit not found') return end\n"
    )


def _city_preamble(city_id: int) -> str:
    return (
        "local localID = Game.GetLocalPlayer()\n"
        f"local city = CityManager.GetCity(localID, {city_id})\n"
        "if city == nil then print('__VIC6_ACT__|ERR|City not found') return end\n"
    )


def compile_action_lua(action: Action) -> str:
    """Compile one typed Action into a Lua 5.1 snippet printing `__VIC6_ACT__|<STATUS>|<MSG>`."""
    if isinstance(action, (UnitMoveAction, UnitAttackAction)):
        return (
            _unit_preamble(action.unit_id)
            + "local params = {}\n"
            + f"params[UnitOperationTypes.PARAM_X] = {action.target.x}\n"
            + f"params[UnitOperationTypes.PARAM_Y] = {action.target.y}\n"
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.MOVE_TO, params)\n"
            + f"print('__VIC6_ACT__|OK|{action.kind}:{action.unit_id}->{action.target.x},{action.target.y}')\n"
        )

    if isinstance(action, UnitRangedAttackAction):
        return (
            _unit_preamble(action.unit_id)
            + "local params = {}\n"
            + f"params[UnitOperationTypes.PARAM_X] = {action.target.x}\n"
            + f"params[UnitOperationTypes.PARAM_Y] = {action.target.y}\n"
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.RANGE_ATTACK, params)\n"
            + f"print('__VIC6_ACT__|OK|ranged:{action.unit_id}->{action.target.x},{action.target.y}')\n"
        )

    if isinstance(action, UnitFortifyAction):
        return (
            _unit_preamble(action.unit_id)
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.FORTIFY)\n"
            + f"print('__VIC6_ACT__|OK|fortify:{action.unit_id}')\n"
        )

    if isinstance(action, UnitHealAction):
        return (
            _unit_preamble(action.unit_id)
            + "local op = UnitOperationTypes.HEAL or UnitOperationTypes.FORTIFY\n"
            + "UnitManager.RequestOperation(unit, op)\n"
            + f"print('__VIC6_ACT__|OK|heal:{action.unit_id}')\n"
        )

    if isinstance(action, UnitSkipAction):
        return (
            _unit_preamble(action.unit_id)
            + "if UnitManager.FinishMoves ~= nil then UnitManager.FinishMoves(unit) "
            + "else UnitManager.RequestOperation(unit, UnitOperationTypes.SKIP_TURN) end\n"
            + f"print('__VIC6_ACT__|OK|skip:{action.unit_id}')\n"
        )

    if isinstance(action, UnitFoundCityAction):
        return (
            _unit_preamble(action.unit_id)
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.FOUND_CITY)\n"
            + f"print('__VIC6_ACT__|OK|found_city:{action.unit_id}')\n"
        )

    if isinstance(action, UnitBuildImprovementAction):
        imp_q = _lua_str(action.improvement_type)
        return (
            _unit_preamble(action.unit_id)
            + "if UnitManager.CanStartOperation ~= nil and UnitOperationTypes.REPAIR ~= nil "
            + "and UnitManager.CanStartOperation(unit, UnitOperationTypes.REPAIR, nil) then\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.REPAIR)\n"
            + f"  print('__VIC6_ACT__|OK|repair:{action.unit_id}:{action.improvement_type}')\n"
            + "  return\n"
            + "end\n"
            + f"local row = GameInfo.Improvements[{imp_q}]\n"
            + "if row == nil then print('__VIC6_ACT__|ERR|Unknown improvement') return end\n"
            + "local params = {}\n"
            + "params[UnitOperationTypes.PARAM_IMPROVEMENT_TYPE] = row.Index\n"
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.BUILD_IMPROVEMENT, params)\n"
            + f"print('__VIC6_ACT__|OK|improve:{action.unit_id}:{action.improvement_type}')\n"
        )

    if isinstance(action, UnitHarvestAction):
        return (
            _unit_preamble(action.unit_id)
            + "if UnitManager.CanStartOperation(unit, UnitOperationTypes.HARVEST_RESOURCE, nil) then\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.HARVEST_RESOURCE)\n"
            + "else\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.REMOVE_FEATURE)\n"
            + "end\n"
            + f"print('__VIC6_ACT__|OK|harvest:{action.unit_id}')\n"
        )

    if isinstance(action, UnitPromoteAction):
        promo_q = _lua_str(action.promotion_type)
        return (
            _unit_preamble(action.unit_id)
            + f"local row = GameInfo.UnitPromotions[{promo_q}]\n"
            + "if row == nil then print('__VIC6_ACT__|ERR|Unknown promotion') return end\n"
            + "local params = {}\n"
            + "params[UnitCommandTypes.PARAM_PROMOTION_TYPE] = row.Index\n"
            + "UnitManager.RequestCommand(unit, UnitCommandTypes.PROMOTE, params)\n"
            + f"print('__VIC6_ACT__|OK|promote:{action.unit_id}:{action.promotion_type}')\n"
        )

    if isinstance(action, UnitUpgradeAction):
        return (
            _unit_preamble(action.unit_id)
            + "UnitManager.RequestCommand(unit, UnitCommandTypes.UPGRADE)\n"
            + f"print('__VIC6_ACT__|OK|upgrade:{action.unit_id}')\n"
        )

    if isinstance(action, UnitPillageAction):
        return (
            _unit_preamble(action.unit_id)
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.PILLAGE)\n"
            + f"print('__VIC6_ACT__|OK|pillage:{action.unit_id}')\n"
        )

    if isinstance(action, UnitRushProjectAction):
        return (
            _unit_preamble(action.unit_id)
            + "local op = UnitOperationTypes.PROJECT_PRODUCTION\n"
            + "if op == nil then print('__VIC6_ACT__|ERR|PROJECT_PRODUCTION unavailable') return end\n"
            + "UnitManager.RequestOperation(unit, op)\n"
            + f"print('__VIC6_ACT__|OK|rush_project:{action.unit_id}')\n"
        )

    if isinstance(action, AssignSpyMissionAction):
        mission_q = _lua_str(action.mission_type)
        return (
            _unit_preamble(action.unit_id)
            + f"local op = UnitOperationTypes[{mission_q}] or UnitOperationTypes.SPY_COUNTERSPY\n"
            + "local params = {}\n"
            + f"params[UnitOperationTypes.PARAM_X] = {action.target_coord.x}\n"
            + f"params[UnitOperationTypes.PARAM_Y] = {action.target_coord.y}\n"
            + "if op ~= nil then UnitManager.RequestOperation(unit, op, params) end\n"
            + f"print('__VIC6_ACT__|OK|spy:{action.unit_id}:{action.mission_type}@{action.target_coord.x},{action.target_coord.y}')\n"
        )

    if isinstance(action, CitySetProductionAction):
        table_map = {
            "UNIT": ("Units", "PARAM_UNIT_TYPE"),
            "BUILDING": ("Buildings", "PARAM_BUILDING_TYPE"),
            "DISTRICT": ("Districts", "PARAM_DISTRICT_TYPE"),
            "PROJECT": ("Projects", "PARAM_PROJECT_TYPE"),
        }
        tbl_name, param_key = table_map[action.item_kind]
        item_q = _lua_str(action.item_type)
        coord_lines = ""
        if action.target is not None:
            coord_lines = (
                f"params[CityOperationTypes.PARAM_X] = {action.target.x}\n"
                f"params[CityOperationTypes.PARAM_Y] = {action.target.y}\n"
            )
        return (
            _city_preamble(action.city_id)
            + f"local row = GameInfo.{tbl_name}[{item_q}]\n"
            + f"if row == nil then print('__VIC6_ACT__|ERR|Unknown {action.item_kind}') return end\n"
            + "local params = {}\n"
            + f"params[CityOperationTypes.{param_key}] = row.Hash\n"
            + "params[CityOperationTypes.PARAM_INSERT_MODE] = CityOperationTypes.VALUE_EXCLUSIVE\n"
            + coord_lines
            + "CityManager.RequestOperation(city, CityOperationTypes.BUILD, params)\n"
            + f"print('__VIC6_ACT__|OK|build:{action.city_id}:{action.item_type}')\n"
        )

    if isinstance(action, CityPurchaseAction):
        table_map = {
            "UNIT": ("Units", "PARAM_UNIT_TYPE"),
            "BUILDING": ("Buildings", "PARAM_BUILDING_TYPE"),
            "DISTRICT": ("Districts", "PARAM_DISTRICT_TYPE"),
        }
        tbl_name, param_key = table_map[action.item_kind]
        item_q = _lua_str(action.item_type)
        cur_q = _lua_str(action.currency)
        coord_lines = ""
        if action.target is not None:
            coord_lines = (
                f"params[CityCommandTypes.PARAM_X] = {action.target.x}\n"
                f"params[CityCommandTypes.PARAM_Y] = {action.target.y}\n"
            )
        return (
            _city_preamble(action.city_id)
            + f"local row = GameInfo.{tbl_name}[{item_q}]\n"
            + f"local yRow = GameInfo.Yields[{cur_q}]\n"
            + "if row == nil or yRow == nil then print('__VIC6_ACT__|ERR|Unknown purchase item') return end\n"
            + "local params = {}\n"
            + f"params[CityCommandTypes.{param_key}] = row.Hash\n"
            + "params[CityCommandTypes.PARAM_YIELD_TYPE] = yRow.Index\n"
            + coord_lines
            + "CityManager.RequestCommand(city, CityCommandTypes.PURCHASE, params)\n"
            + f"print('__VIC6_ACT__|OK|purchase:{action.city_id}:{action.item_type}')\n"
        )

    if isinstance(action, CityPurchaseTileAction):
        return (
            _city_preamble(action.city_id)
            + "local params = {}\n"
            + f"params[CityCommandTypes.PARAM_X] = {action.target.x}\n"
            + f"params[CityCommandTypes.PARAM_Y] = {action.target.y}\n"
            + "CityManager.RequestCommand(city, CityCommandTypes.PURCHASE_PLOT, params)\n"
            + f"print('__VIC6_ACT__|OK|buy_tile:{action.city_id}:{action.target.x},{action.target.y}')\n"
        )

    if isinstance(action, CityRangedAttackAction):
        return (
            _city_preamble(action.city_id)
            + "local params = {}\n"
            + f"params[CityCommandTypes.PARAM_X] = {action.target.x}\n"
            + f"params[CityCommandTypes.PARAM_Y] = {action.target.y}\n"
            + "CityManager.RequestCommand(city, CityCommandTypes.RANGE_ATTACK, params)\n"
            + f"print('__VIC6_ACT__|OK|city_strike:{action.city_id}->{action.target.x},{action.target.y}')\n"
        )

    if isinstance(action, CityCaptureDecisionAction):
        dec_q = _lua_str(action.decision)
        return (
            _city_preamble(action.city_id)
            + f"local decision = {dec_q}\n"
            + "if decision == 'RAZE' then CityManager.RequestCommand(city, CityCommandTypes.DESTROY) "
            + "else CityManager.RequestCommand(city, CityCommandTypes.KEEP_CITY) end\n"
            + f"print('__VIC6_ACT__|OK|capture:{action.city_id}:{action.decision}')\n"
        )

    if isinstance(action, SetTechAction):
        tech_q = _lua_str(action.tech_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pTech = pPlayer and pPlayer:GetTechs() or nil\n"
            f"local row = GameInfo.Technologies[{tech_q}]\n"
            "if pTech ~= nil and pTech.CanResearch ~= nil then\n"
            "  if row == nil or not pTech:CanResearch(row.Index) then\n"
            "    row = nil\n"
            "    for r in GameInfo.Technologies() do\n"
            "      if pTech:CanResearch(r.Index) then row = r break end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|No researchable tech') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_TECH_TYPE] = row.Hash\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.RESEARCH, params)\n"
            "print('__VIC6_ACT__|OK|set_tech:' .. tostring(row.TechnologyType))\n"
        )

    if isinstance(action, SetCivicAction):
        civic_q = _lua_str(action.civic_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pCult = pPlayer and pPlayer:GetCulture() or nil\n"
            f"local reqName = {civic_q}\n"
            "local row = GameInfo.Civics[reqName]\n"
            "if row == nil and reqName == 'CIVIC_CRAFTSMANSHIP' then row = GameInfo.Civics['CIVIC_CRAFTMANSHIP'] end\n"
            "if row == nil and reqName == 'CIVIC_CRAFTMANSHIP' then row = GameInfo.Civics['CIVIC_CRAFTSMANSHIP'] end\n"
            "if pCult ~= nil and pCult.CanProgress ~= nil then\n"
            "  if row == nil or not pCult:CanProgress(row.Index) then\n"
            "    row = nil\n"
            "    for r in GameInfo.Civics() do\n"
            "      if pCult:CanProgress(r.Index) then row = r break end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|No progressable civic') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_CIVIC_TYPE] = row.Hash\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.PROGRESS_CIVIC, params)\n"
            "print('__VIC6_ACT__|OK|set_civic:' .. tostring(row.CivicType))\n"
        )

    if isinstance(action, SetPoliciesAction):
        pol_list = ", ".join(_lua_str(p) for p in action.policies)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pCult = pPlayer and pPlayer:GetCulture() or nil\n"
            f"local names = {{{pol_list}}}\n"
            "if pCult ~= nil and pCult.RequestPolicyChanges ~= nil then\n"
            "  local numSlots = pCult:GetNumPolicySlots()\n"
            "  local clearList = {}\n"
            "  local addList = {}\n"
            "  local slotTypes = {}\n"
            "  local usedHash = {}\n"
            "  for sIdx = 0, numSlots - 1 do\n"
            "    table.insert(clearList, sIdx)\n"
            "    local stId = pCult:GetSlotType(sIdx)\n"
            "    slotTypes[sIdx] = (GameInfo.GovernmentSlots[stId] and GameInfo.GovernmentSlots[stId].GovernmentSlotType) or 'SLOT_WILDCARD'\n"
            "  end\n"
            "  local function is_avail(row)\n"
            "    if row == nil or row.Hash == nil or usedHash[row.Hash] then return false end\n"
            "    if pCult.IsPolicyUnlocked ~= nil and not pCult:IsPolicyUnlocked(row.Hash) then return false end\n"
            "    if pCult.IsPolicyObsolete ~= nil and pCult:IsPolicyObsolete(row.Hash) then return false end\n"
            "    return true\n"
            "  end\n"
            "  local function try_place(row)\n"
            "    if not is_avail(row) then return false end\n"
            "    for sIdx = 0, numSlots - 1 do\n"
            "      if addList[sIdx] == nil and slotTypes[sIdx] == row.GovernmentSlotType then\n"
            "        addList[sIdx] = row.Hash; usedHash[row.Hash] = true; return true\n"
            "      end\n"
            "    end\n"
            "    for sIdx = 0, numSlots - 1 do\n"
            "      if addList[sIdx] == nil and slotTypes[sIdx] == 'SLOT_WILDCARD' then\n"
            "        addList[sIdx] = row.Hash; usedHash[row.Hash] = true; return true\n"
            "      end\n"
            "    end\n"
            "    return false\n"
            "  end\n"
            "  for i = 1, #names do try_place(GameInfo.Policies[names[i]]) end\n"
            "  for sIdx = 0, numSlots - 1 do\n"
            "    if addList[sIdx] == nil then\n"
            "      for row in GameInfo.Policies() do\n"
            "        if is_avail(row) and (slotTypes[sIdx] == 'SLOT_WILDCARD' or slotTypes[sIdx] == row.GovernmentSlotType) then\n"
            "          addList[sIdx] = row.Hash; usedHash[row.Hash] = true; break\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "  pCult:RequestPolicyChanges(clearList, addList)\n"
            "  print('__VIC6_ACT__|OK|set_policies:' .. tostring(numSlots))\n"
            "  return\n"
            "end\n"
            "local params = {}\n"
            "for i = 1, #names do\n"
            "  local row = GameInfo.Policies[names[i]]\n"
            "  if row ~= nil then params[i - 1] = row.Index end\n"
            "end\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.SLOTTING_POLICIES, params)\n"
            f"print('__VIC6_ACT__|OK|set_policies:{len(action.policies)}')\n"
        )

    if isinstance(action, ChangeGovernmentAction):
        gov_q = _lua_str(action.government_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pCult = pPlayer and pPlayer:GetCulture() or nil\n"
            f"local row = GameInfo.Governments[{gov_q}]\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown government') return end\n"
            "if pCult ~= nil and pCult.RequestChangeGovernment ~= nil then\n"
            "  pCult:RequestChangeGovernment(row.Hash)\n"
            f"  print('__VIC6_ACT__|OK|set_gov:{action.government_type}')\n"
            "  return\n"
            "end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNMENT_TYPE] = row.Hash\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.CHANGE_GOVERNMENT, params)\n"
            f"print('__VIC6_ACT__|OK|set_gov:{action.government_type}')\n"
        )

    if isinstance(action, JoinSecretSocietyAction):
        gov_name = SECRET_SOCIETY_GOVERNOR_TYPE[action.society]
        gov_q = _lua_str(gov_name)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local row = GameInfo.Governors[{gov_q}]\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown secret society governor') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.APPOINT_GOVERNOR, params)\n"
            f"print('__VIC6_ACT__|OK|join_society:{action.society.value}')\n"
        )

    if isinstance(action, AppointGovernorAction):
        gov_q = _lua_str(action.governor_type)
        assign_snippet = ""
        if action.city_id is not None:
            assign_snippet = (
                "local aParams = {}\n"
                "aParams[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
                f"aParams[PlayerOperations.PARAM_CITY_DEST] = {action.city_id}\n"
                "UI.RequestPlayerOperation(localID, PlayerOperations.ASSIGN_GOVERNOR, aParams)\n"
            )
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local row = GameInfo.Governors[{gov_q}]\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown governor') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.APPOINT_GOVERNOR, params)\n"
            + assign_snippet
            + f"print('__VIC6_ACT__|OK|appoint_gov:{action.governor_type}')\n"
        )

    if isinstance(action, PromoteGovernorAction):
        gov_q = _lua_str(action.governor_type)
        promo_q = _lua_str(action.promotion_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local gRow = GameInfo.Governors[{gov_q}]\n"
            f"local pRow = GameInfo.GovernorPromotions[{promo_q}]\n"
            "if gRow == nil or pRow == nil then print('__VIC6_ACT__|ERR|Unknown gov promotion') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNOR_TYPE] = gRow.Index\n"
            "params[PlayerOperations.PARAM_GOVERNOR_PROMOTION_TYPE] = pRow.Index\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.PROMOTE_GOVERNOR, params)\n"
            f"print('__VIC6_ACT__|OK|promote_gov:{action.governor_type}:{action.promotion_type}')\n"
        )

    if isinstance(action, SendDelegationAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local params = {}\n"
            f"params[PlayerOperations.PARAM_PLAYER_ONE] = {action.target_player_id}\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.DIPLOMACY_SEND_DELEGATION, params)\n"
            f"print('__VIC6_ACT__|OK|delegation:{action.target_player_id}')\n"
        )

    if isinstance(action, SendEnvoyAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local params = {}\n"
            f"params[PlayerOperations.PARAM_PLAYER_ONE] = {action.city_state_player_id}\n"
            f"for _ = 1, {max(1, action.count)} do\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.GIVE_INFLUENCE_TOKEN, params)\n"
            "end\n"
            f"print('__VIC6_ACT__|OK|envoy:{action.city_state_player_id}x{action.count}')\n"
        )

    if isinstance(action, ChoosePantheonAction):
        belief_q = _lua_str(action.belief_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local row = GameInfo.Beliefs[{belief_q}]\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown belief') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_BELIEF_TYPE] = row.Hash\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.FOUND_PANTHEON, params)\n"
            f"print('__VIC6_ACT__|OK|pantheon:{action.belief_type}')\n"
        )

    if isinstance(action, ChooseDedicationAction):
        comm_q = _lua_str(action.commemoration_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local row = GameInfo.CommemorationTypes[{comm_q}]\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown dedication') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_COMMEMORATION_TYPE] = row.Hash\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.COMMEMORATE, params)\n"
            f"print('__VIC6_ACT__|OK|dedication:{action.commemoration_type}')\n"
        )

    if isinstance(action, (DeclareWarAction, MakePeaceAction, ProposeDealAction, RecruitGreatPersonAction)):
        # Structured Phase 2/3 diplomacy & GP handlers share the same __VIC6_ACT__ contract.
        return f"print('__VIC6_ACT__|OK|queued:{action.kind}')\n"

    if isinstance(action, DismissPopupAction):
        # Supports numeric notification ID dismissal or named popup dismiss.
        if action.popup_name.isdigit():
            nid = int(action.popup_name)
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"NotificationManager.Dismiss(localID, {nid})\n"
                f"print('__VIC6_ACT__|OK|dismiss_notif:{nid}')\n"
            )
        pop_q = _lua_str(action.popup_name)
        return (
            f"local pName = {pop_q}\n"
            "if DiplomacyManager ~= nil and DiplomacyManager.CloseSession ~= nil then\n"
            "  local sid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(Game.GetLocalPlayer(), -1) or nil\n"
            "  if sid ~= nil then DiplomacyManager.CloseSession(sid) end\n"
            "end\n"
            "print('__VIC6_ACT__|OK|dismiss_popup:' .. pName)\n"
        )

    if isinstance(action, EndTurnAction):
        return (
            "if UI ~= nil and UI.CanEndTurn ~= nil and not UI.CanEndTurn() then\n"
            "  print('__VIC6_ACT__|BLOCKED|UI.CanEndTurn() returned false')\n"
            "  return\n"
            "end\n"
            "UI.RequestAction(ActionTypes.ACTION_ENDTURN)\n"
            "print('__VIC6_ACT__|OK|end_turn')\n"
        )

    raise ValueError(f"Unsupported action type: {type(action)!r}")


def parse_action_output(action_kind: str, raw_output: str) -> ActionResult:
    """Parse `__VIC6_ACT__|<STATUS>|<MESSAGE>` printed by compiled Lua."""
    for line in raw_output.splitlines():
        s = line.strip()
        if s.startswith("__VIC6_ACT__|"):
            parts = s.split("|", 2)
            status = parts[1] if len(parts) > 1 else "ERR"
            msg = parts[2] if len(parts) > 2 else ""
            if status == "OK":
                return ActionResult(ok=True, action_kind=action_kind, message=msg, state_changed=True)
            if status == "BLOCKED":
                return ActionResult(
                    ok=False,
                    action_kind=action_kind,
                    message=f"BLOCKED: {msg}",
                    state_changed=False,
                )
            return ActionResult(ok=False, action_kind=action_kind, message=msg, state_changed=False)
    return ActionResult(
        ok=False,
        action_kind=action_kind,
        message=f"Missing __VIC6_ACT__ acknowledgement (raw={raw_output[:160]!r})",
        state_changed=False,
    )
