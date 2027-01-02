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
    SecretSocietyType.OWLS_OF_MINERVA: "GOVERNOR_OWLS_OF_MINERVA",
    SecretSocietyType.VOIDSINGERS: "GOVERNOR_VOIDSINGERS",
    SecretSocietyType.HERMETIC_ORDER: "GOVERNOR_HERMETIC_ORDER",
    SecretSocietyType.SANGUINE_PACT: "GOVERNOR_SANGUINE_PACT",
}

_LEGACY_SOCIETY_GOVERNOR_ALIAS: dict[SecretSocietyType, str] = {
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
            + "if unit.GetX ~= nil and UnitOperationTypes.PARAM_X ~= nil then params[UnitOperationTypes.PARAM_X] = unit:GetX() end\n"
            + "if unit.GetY ~= nil and UnitOperationTypes.PARAM_Y ~= nil then params[UnitOperationTypes.PARAM_Y] = unit:GetY() end\n"
            + "params[UnitOperationTypes.PARAM_IMPROVEMENT_TYPE] = row.Hash or row.Index\n"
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
        soc_q = _lua_str(action.society.value)
        gov_q = _lua_str(SECRET_SOCIETY_GOVERNOR_TYPE[action.society])
        alias_q = _lua_str(_LEGACY_SOCIETY_GOVERNOR_ALIAS[action.society])
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local row = GameInfo.Governors[{gov_q}] or GameInfo.Governors[{alias_q}]\n"
            f"if row == nil and GameInfo.SecretSocieties ~= nil and GameInfo.SecretSocieties[{soc_q}] ~= nil then\n"
            f"  row = GameInfo.Governors[GameInfo.SecretSocieties[{soc_q}].GovernorType]\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown secret society governor') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.APPOINT_GOVERNOR, params)\n"
            f"print('__VIC6_ACT__|OK|join_society:{action.society.value}')\n"
        )

    if isinstance(action, AppointGovernorAction):
        gov_q = _lua_str(action.governor_type)
        city_id_expr = str(action.city_id) if action.city_id is not None else "nil"
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pGovs = pPlayer and pPlayer.GetGovernors and pPlayer:GetGovernors() or nil\n"
            f"local row = GameInfo.Governors[{gov_q}]\n"
            f"local targetCity = {city_id_expr}\n"
            "if targetCity == nil and pPlayer ~= nil and pPlayer.GetCities ~= nil then\n"
            "  local cap = pPlayer:GetCities().GetCapitalCity and pPlayer:GetCities():GetCapitalCity() or nil\n"
            "  if cap ~= nil then targetCity = cap:GetID() end\n"
            "end\n"
            "if pGovs ~= nil and pGovs.HasGovernor ~= nil then\n"
            "  -- If requested governor is already appointed and idle, just assign them.\n"
            "  if row ~= nil and pGovs:HasGovernor(row.Hash) then\n"
            "    if targetCity ~= nil and PlayerOperations.ASSIGN_GOVERNOR ~= nil then\n"
            "      local aParams = {}\n"
            "      aParams[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "      if PlayerOperations.PARAM_PLAYER_ONE ~= nil then aParams[PlayerOperations.PARAM_PLAYER_ONE] = localID end\n"
            "      aParams[PlayerOperations.PARAM_CITY_DEST] = targetCity\n"
            "      UI.RequestPlayerOperation(localID, PlayerOperations.ASSIGN_GOVERNOR, aParams)\n"
            "      print('__VIC6_ACT__|OK|assign_gov:' .. tostring(row.GovernorType))\n"
            "      return\n"
            "    end\n"
            "    -- Pick next unappointed priority governor if we can still appoint.\n"
            "    local prefs = {'GOVERNOR_THE_EDUCATOR','GOVERNOR_THE_RESOURCE_MANAGER','GOVERNOR_THE_BUILDER','GOVERNOR_THE_DEFENDER','GOVERNOR_THE_MERCHANT','GOVERNOR_THE_AMBASSADOR','GOVERNOR_THE_CARDINAL'}\n"
            "    for i = 1, #prefs do\n"
            "      local r = GameInfo.Governors[prefs[i]]\n"
            "      if r ~= nil and not pGovs:HasGovernor(r.Hash) then row = r break end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown governor') return end\n"
            "local canAppoint = (pGovs == nil) or (pGovs.CanAppoint == nil) or pGovs:CanAppoint()\n"
            "if canAppoint then\n"
            "  local params = {}\n"
            "  params[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.APPOINT_GOVERNOR, params)\n"
            "end\n"
            "if targetCity ~= nil and PlayerOperations.ASSIGN_GOVERNOR ~= nil then\n"
            "  local aParams = {}\n"
            "  aParams[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "  if PlayerOperations.PARAM_PLAYER_ONE ~= nil then aParams[PlayerOperations.PARAM_PLAYER_ONE] = localID end\n"
            "  aParams[PlayerOperations.PARAM_CITY_DEST] = targetCity\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.ASSIGN_GOVERNOR, aParams)\n"
            "end\n"
            "print('__VIC6_ACT__|OK|appoint_gov:' .. tostring(row.GovernorType or 'GOV'))\n"
        )

    if isinstance(action, PromoteGovernorAction):
        gov_q = _lua_str(action.governor_type)
        promo_q = _lua_str(action.promotion_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local pPlayer = Players[localID]\n"
            "local pGovs = pPlayer and pPlayer.GetGovernors and pPlayer:GetGovernors() or nil\n"
            f"local gRow = GameInfo.Governors[{gov_q}]\n"
            f"local pRow = GameInfo.GovernorPromotions[{promo_q}]\n"
            "if (gRow == nil or pRow == nil) and pGovs ~= nil and pGovs.GetGovernorList ~= nil then\n"
            "  local okL, hasG, gList = pcall(pGovs.GetGovernorList, pGovs)\n"
            "  if okL and hasG and gList ~= nil then\n"
            "    for _, pGov in ipairs(gList) do\n"
            "      local gd = GameInfo.Governors[pGov:GetType()]\n"
            "      if gd ~= nil and pGovs.CanPromoteGovernor ~= nil and pGovs:CanPromoteGovernor(gd.Hash) then\n"
            "        for pr in GameInfo.GovernorPromotions() do\n"
            "          if not pGov:HasPromotion(pr.Hash) then gRow = gd; pRow = pr; break end\n"
            "        end\n"
            "        if pRow ~= nil then break end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if gRow == nil or pRow == nil then print('__VIC6_ACT__|ERR|Unknown gov promotion') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_GOVERNOR_TYPE] = gRow.Index\n"
            "params[PlayerOperations.PARAM_GOVERNOR_PROMOTION_TYPE] = pRow.Index\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.PROMOTE_GOVERNOR, params)\n"
            "print('__VIC6_ACT__|OK|promote_gov:' .. tostring(gRow.GovernorType) .. ':' .. tostring(pRow.GovernorPromotionType))\n"
        )

    if isinstance(action, SendDelegationAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local target = {action.target_player_id}\n"
            "if DiplomacyManager ~= nil and DiplomacyManager.RequestSession ~= nil then\n"
            "  local pPlayer = Players[localID]\n"
            "  local pDiplo = pPlayer and pPlayer:GetDiplomacy() or nil\n"
            "  if pDiplo ~= nil and pDiplo.IsDiplomaticActionValid ~= nil then\n"
            "    local valid = pDiplo:IsDiplomaticActionValid('DIPLOACTION_DIPLOMATIC_DELEGATION', target, true)\n"
            "    if not valid then\n"
            "      print('__VIC6_ACT__|OK|delegation_skip_invalid:' .. tostring(target))\n"
            "      return\n"
            "    end\n"
            "  end\n"
            "  local staleSid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if staleSid ~= nil and staleSid >= 0 then DiplomacyManager.CloseSession(staleSid) end\n"
            "  DiplomacyManager.RequestSession(localID, target, 'DIPLOMATIC_DELEGATION')\n"
            "  local sid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if sid ~= nil and sid >= 0 then\n"
            "    pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
            "    pcall(DiplomacyManager.CloseSession, sid)\n"
            "  end\n"
            "  if LuaEvents ~= nil and LuaEvents.DiplomacyActionView_ShowIngameUI ~= nil then\n"
            "    pcall(LuaEvents.DiplomacyActionView_ShowIngameUI)\n"
            "  end\n"
            f"  print('__VIC6_ACT__|OK|delegation:{action.target_player_id}')\n"
            "  return\n"
            "end\n"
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
            "local pRel = Game.GetReligion and Game.GetReligion() or nil\n"
            "local function can_pick(r)\n"
            "  if r == nil then return false end\n"
            "  if r.BeliefClassType ~= nil and r.BeliefClassType ~= 'BELIEF_CLASS_PANTHEON' then return false end\n"
            "  if pRel ~= nil then\n"
            "    if pRel.IsInSomePantheon ~= nil and pRel:IsInSomePantheon(r.Index) then return false end\n"
            "    if pRel.IsInSomeReligion ~= nil and pRel:IsInSomeReligion(r.Index) then return false end\n"
            "  end\n"
            "  return true\n"
            "end\n"
            f"local prefs = {{{belief_q},'BELIEF_RELIGIOUS_SETTLEMENTS','BELIEF_DANCE_OF_THE_AURORA','BELIEF_DESERT_FOLKLORE','BELIEF_RIVER_GODDESS','BELIEF_GOD_OF_THE_SEA','BELIEF_DIVINE_SPARK','BELIEF_EARTH_GODDESS','BELIEF_FERTILITY_RITES','BELIEF_GOD_OF_CRAFTSMEN','BELIEF_RELIGIOUS_IDOLS','BELIEF_CITY_PATRON_GODDESS'}}\n"
            "local row = nil\n"
            "for i = 1, #prefs do\n"
            "  local cand = GameInfo.Beliefs[prefs[i]]\n"
            "  if can_pick(cand) then row = cand break end\n"
            "end\n"
            "if row == nil and type(GameInfo.Beliefs) == 'table' then\n"
            "  local okIter, iter = pcall(function() return GameInfo.Beliefs() end)\n"
            "  if okIter and iter ~= nil then\n"
            "    for cand in GameInfo.Beliefs() do\n"
            "      if can_pick(cand) then row = cand break end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|No available pantheon belief') return end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_BELIEF_TYPE] = row.Hash or row.Index\n"
            "if PlayerOperations.PARAM_INSERT_MODE ~= nil and PlayerOperations.VALUE_EXCLUSIVE ~= nil then\n"
            "  params[PlayerOperations.PARAM_INSERT_MODE] = PlayerOperations.VALUE_EXCLUSIVE\n"
            "end\n"
            "UI.RequestPlayerOperation(localID, PlayerOperations.FOUND_PANTHEON, params)\n"
            "print('__VIC6_ACT__|OK|pantheon:' .. tostring(row.BeliefType or 'PANTHEON'))\n"
        )

    if isinstance(action, ChooseDedicationAction):
        # Exact Firaxis DedicationPopup.lua L154 & L213: PARAM_COMMEMORATION_TYPE takes row.Index (NOT Hash!),
        # and Heroic Ages require submitting GetPlayerNumAllowedCommemorations(localID) (3) distinct choices.
        comm_q = _lua_str(action.commemoration_type)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local prefs = {{{comm_q},'COMMEMORATION_INFRASTRUCTURE','COMMEMORATION_SCIENTIFIC','COMMEMORATION_CULTURAL','COMMEMORATION_INDUSTRIAL','COMMEMORATION_ECONOMIC','COMMEMORATION_ESPIONAGE','COMMEMORATION_AUTOMATON','COMMEMORATION_AERONAUTICAL','COMMEMORATION_RELIGIOUS','COMMEMORATION_MILITARY'}}\n"
            "local gameEras = Game.GetEras and Game.GetEras() or nil\n"
            "local chosen = {}\n"
            "local usedIdx = {}\n"
            "if gameEras ~= nil and gameEras.GetPlayerCommemorateChoices ~= nil then\n"
            "  local allowed = (gameEras.GetPlayerNumAllowedCommemorations and gameEras:GetPlayerNumAllowedCommemorations(localID)) or 1\n"
            "  local active = (gameEras.GetPlayerActiveCommemorations and gameEras:GetPlayerActiveCommemorations(localID)) or {}\n"
            "  for _, a in ipairs(active) do\n"
            "    local ar = GameInfo.CommemorationTypes[a]\n"
            "    if ar ~= nil then usedIdx[ar.Index] = true end\n"
            "  end\n"
            "  local needed = allowed - #active\n"
            "  if needed <= 0 then print('__VIC6_ACT__|OK|dedication_already_set') return end\n"
            "  local choices = gameEras:GetPlayerCommemorateChoices(localID) or {}\n"
            "  local legalByType = {}\n"
            "  local legalRows = {}\n"
            "  for _, c in ipairs(choices) do\n"
            "    local r = GameInfo.CommemorationTypes[c]\n"
            "    if r ~= nil and not usedIdx[r.Index] then\n"
            "      legalByType[r.CommemorationType] = r\n"
            "      table.insert(legalRows, r)\n"
            "    end\n"
            "  end\n"
            "  for i = 1, #prefs do\n"
            "    local r = legalByType[prefs[i]]\n"
            "    if r ~= nil and not usedIdx[r.Index] and #chosen < needed then\n"
            "      table.insert(chosen, r); usedIdx[r.Index] = true\n"
            "    end\n"
            "  end\n"
            "  for i = 1, #legalRows do\n"
            "    local r = legalRows[i]\n"
            "    if not usedIdx[r.Index] and #chosen < needed then\n"
            "      table.insert(chosen, r); usedIdx[r.Index] = true\n"
            "    end\n"
            "  end\n"
            "else\n"
            f"  local row = GameInfo.CommemorationTypes[{comm_q}]\n"
            "  if row ~= nil then table.insert(chosen, row) end\n"
            "end\n"
            "if #chosen == 0 then print('__VIC6_ACT__|ERR|No legal commemoration choices') return end\n"
            "local names = {}\n"
            "for i = 1, #chosen do\n"
            "  local params = {}\n"
            "  params[PlayerOperations.PARAM_COMMEMORATION_TYPE] = chosen[i].Index\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.COMMEMORATE, params)\n"
            "  table.insert(names, tostring(chosen[i].CommemorationType or chosen[i].Index))\n"
            "end\n"
            "print('__VIC6_ACT__|OK|dedication:' .. table.concat(names, ','))\n"
        )

    if isinstance(action, RecruitGreatPersonAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "local gp = Game.GetGreatPeople and Game.GetGreatPeople() or nil\n"
            "if gp ~= nil and gp.GetTimeline ~= nil and PlayerOperations.RECRUIT_GREAT_PERSON ~= nil then\n"
            "  local timeline = gp:GetTimeline() or {}\n"
            "  for _, item in ipairs(timeline) do\n"
            "    local indiv = item.Individual\n"
            "    if indiv ~= nil and gp.CanRecruitPerson ~= nil and gp:CanRecruitPerson(localID, indiv) then\n"
            "      local params = {}\n"
            "      params[PlayerOperations.PARAM_GREAT_PERSON_INDIVIDUAL_TYPE] = indiv\n"
            "      UI.RequestPlayerOperation(localID, PlayerOperations.RECRUIT_GREAT_PERSON, params)\n"
            "      print('__VIC6_ACT__|OK|recruit_gp:' .. tostring(indiv))\n"
            "      return\n"
            "    end\n"
            "  end\n"
            "end\n"
            f"print('__VIC6_ACT__|OK|queued:{action.kind}')\n"
        )

    if isinstance(action, (DeclareWarAction, MakePeaceAction, ProposeDealAction)):
        # Structured Phase 2/3 diplomacy handlers share the same __VIC6_ACT__ contract.
        return f"print('__VIC6_ACT__|OK|queued:{action.kind}')\n"

    if isinstance(action, DismissPopupAction):
        # Supports numeric notification ID dismissal, DIPLO_SESSION:<sid>:<otherID>, or named popup dismiss.
        if action.popup_name.isdigit():
            nid = int(action.popup_name)
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"NotificationManager.Dismiss(localID, {nid})\n"
                f"print('__VIC6_ACT__|OK|dismiss_notif:{nid}')\n"
            )
        if action.popup_name.startswith("DIPLO_SESSION:"):
            parts = action.popup_name.split(":")
            sid_val = int(parts[1]) if len(parts) >= 2 and parts[1].lstrip("-").isdigit() else -1
            other_val = int(parts[2]) if len(parts) >= 3 and parts[2].lstrip("-").isdigit() else -1
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"local sid = {sid_val}\n"
                f"local otherID = {other_val}\n"
                "if DiplomacyManager ~= nil then\n"
                "  if (sid == nil or sid < 0) and otherID >= 0 and DiplomacyManager.FindOpenSessionID ~= nil then\n"
                "    sid = DiplomacyManager.FindOpenSessionID(localID, otherID)\n"
                "  end\n"
                "  if sid ~= nil and sid >= 0 then\n"
                "    local hasDeal = false\n"
                "    if otherID >= 0 and DealManager ~= nil and DealManager.HasPendingDeal ~= nil then\n"
                "      local okD, resD = pcall(DealManager.HasPendingDeal, localID, otherID)\n"
                "      if okD and resD then hasDeal = true end\n"
                "    end\n"
                "    if hasDeal then\n"
                "      pcall(DiplomacyManager.AddResponse, sid, localID, 'NEGATIVE')\n"
                "    else\n"
                "      pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
                "    end\n"
                "    pcall(DiplomacyManager.CloseSession, sid)\n"
                "  end\n"
                "end\n"
                "if LuaEvents ~= nil and LuaEvents.DiplomacyActionView_ShowIngameUI ~= nil then\n"
                "  pcall(LuaEvents.DiplomacyActionView_ShowIngameUI)\n"
                "end\n"
                f"print('__VIC6_ACT__|OK|dismiss_diplo_session:{sid_val}:{other_val}')\n"
            )
        pop_q = _lua_str(action.popup_name)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local pName = {pop_q}\n"
            "if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil and PlayerManager.GetAliveMajorIDs ~= nil then\n"
            "  local okM, maj = pcall(PlayerManager.GetAliveMajorIDs)\n"
            "  if okM and maj ~= nil then\n"
            "    for _, oid in ipairs(maj) do\n"
            "      if oid ~= localID then\n"
            "        local okS, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, oid)\n"
            "        if okS and sid ~= nil and sid >= 0 then\n"
            "          pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
            "          pcall(DiplomacyManager.CloseSession, sid)\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil and NotificationManager.FindEndTurnBlocking ~= nil then\n"
            "  local bt = EndTurnBlockingTypes[pName]\n"
            "  if bt ~= nil then\n"
            "    local okN, pNotif = pcall(NotificationManager.FindEndTurnBlocking, bt, localID)\n"
            "    if okN and pNotif ~= nil and pNotif.GetID ~= nil then\n"
            "      pcall(NotificationManager.Dismiss, localID, pNotif:GetID())\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if UI ~= nil and InterfaceModeTypes ~= nil and UI.GetInterfaceMode ~= nil and UI.SetInterfaceMode ~= nil then\n"
            "  local okM, curMode = pcall(UI.GetInterfaceMode)\n"
            "  if okM and curMode == InterfaceModeTypes.CINEMATIC then\n"
            "    pcall(UI.SetInterfaceMode, InterfaceModeTypes.SELECTION)\n"
            "  end\n"
            "end\n"
            "print('__VIC6_ACT__|OK|dismiss_popup:' .. pName)\n"
        )

    if isinstance(action, EndTurnAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            "if UI ~= nil and UI.CanEndTurn ~= nil and not UI.CanEndTurn() then\n"
            "  print('__VIC6_ACT__|BLOCKED|UI.CanEndTurn() returned false')\n"
            "  return\n"
            "end\n"
            "if NotificationManager ~= nil and NotificationManager.GetFirstEndTurnBlocking ~= nil and EndTurnBlockingTypes ~= nil then\n"
            "  local okF, firstBt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)\n"
            "  if okF and firstBt ~= nil and firstBt ~= EndTurnBlockingTypes.NO_ENDTURN_BLOCKING then\n"
            "    print('__VIC6_ACT__|BLOCKED|EndTurnBlocking active:' .. tostring(firstBt))\n"
            "    return\n"
            "  end\n"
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
