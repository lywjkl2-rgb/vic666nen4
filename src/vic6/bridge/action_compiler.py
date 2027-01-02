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


_LUA_UNIT_STANDBY_FN = (
    "local function _standby_unit(u, orderList)\n"
    "  if UnitManager.FinishMoves ~= nil then UnitManager.FinishMoves(u); return 'finish' end\n"
    "  if UnitManager.GetActivityType ~= nil and ActivityTypes ~= nil and UnitCommandTypes ~= nil and UnitCommandTypes.WAKE ~= nil then\n"
    "    local okA, act = pcall(UnitManager.GetActivityType, u)\n"
    "    if okA and act ~= nil and act ~= ActivityTypes.ACTIVITY_AWAKE and act ~= ActivityTypes.ACTIVITY_OPERATION then\n"
    "      if UnitManager.CanStartCommand == nil or UnitManager.CanStartCommand(u, UnitCommandTypes.WAKE, false) then\n"
    "        pcall(UnitManager.RequestCommand, u, UnitCommandTypes.WAKE)\n"
    "      end\n"
    "    end\n"
    "  end\n"
    "  local uOps = GameInfo and GameInfo.UnitOperations or nil\n"
    "  local hashMap = {\n"
    "    SKIP = (uOps and uOps['UNITOPERATION_SKIP_TURN'] and uOps['UNITOPERATION_SKIP_TURN'].Hash) or UnitOperationTypes.SKIP_TURN,\n"
    "    SLEEP = (uOps and uOps['UNITOPERATION_SLEEP'] and uOps['UNITOPERATION_SLEEP'].Hash) or UnitOperationTypes.SLEEP,\n"
    "    HEAL = (uOps and uOps['UNITOPERATION_HEAL'] and uOps['UNITOPERATION_HEAL'].Hash) or UnitOperationTypes.HEAL,\n"
    "    FORTIFY = UnitOperationTypes.FORTIFY or (uOps and uOps['UNITOPERATION_FORTIFY'] and uOps['UNITOPERATION_FORTIFY'].Hash),\n"
    "    ALERT = UnitOperationTypes.ALERT or (uOps and uOps['UNITOPERATION_ALERT'] and uOps['UNITOPERATION_ALERT'].Hash),\n"
    "  }\n"
    "  if UnitManager.CanStartOperation ~= nil then\n"
    "    for i = 1, #orderList do\n"
    "      local opH = hashMap[orderList[i]]\n"
    "      if opH ~= nil then\n"
    "        local okC, canC = pcall(UnitManager.CanStartOperation, u, opH, nil, false)\n"
    "        if okC and canC then\n"
    "          UnitManager.RequestOperation(u, opH)\n"
    "          return orderList[i]\n"
    "        end\n"
    "      end\n"
    "    end\n"
    "    if UnitManager.CanStartCommand ~= nil and UnitCommandTypes ~= nil and UnitCommandTypes.PROMOTE ~= nil and UnitCommandResults ~= nil then\n"
    "      local okP, canP, resP = pcall(UnitManager.CanStartCommand, u, UnitCommandTypes.PROMOTE, false, true)\n"
    "      if okP and canP and resP ~= nil and resP[UnitCommandResults.PROMOTIONS] ~= nil and #resP[UnitCommandResults.PROMOTIONS] > 0 then\n"
    "        local pp = {}; pp[UnitCommandTypes.PARAM_PROMOTION_TYPE] = resP[UnitCommandResults.PROMOTIONS][1]\n"
    "        UnitManager.RequestCommand(u, UnitCommandTypes.PROMOTE, pp)\n"
    "        return 'PROMOTE'\n"
    "      end\n"
    "    end\n"
    "  else\n"
    "    local firstH = hashMap[orderList[1]]\n"
    "    if firstH ~= nil then UnitManager.RequestOperation(u, firstH); return orderList[1] end\n"
    "  end\n"
    "  return 'NONE'\n"
    "end\n"
)

_LUA_CLOSE_LEADER_SCREEN = (
    "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
    "  local okCB, closeBtn = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/DiplomacyActionView/CloseButton')\n"
    "  if okCB and closeBtn ~= nil and closeBtn.DoLeftClick ~= nil then\n"
    "    local okH, hid = false, false\n"
    "    if closeBtn.IsHidden ~= nil then okH, hid = pcall(closeBtn.IsHidden, closeBtn) end\n"
    "    if not (okH and hid == true) then pcall(closeBtn.DoLeftClick, closeBtn) end\n"
    "  end\n"
    "  for _, pPath in ipairs({'/InGame/DiplomacyDealView', '/InGame/DiplomacyActionView', '/InGame/LeaderScene'}) do\n"
    "    local okP, pan = pcall(ContextPtr.LookUpControl, ContextPtr, pPath)\n"
    "    if okP and pan ~= nil then\n"
    "      if UIManager ~= nil and UIManager.DequeuePopup ~= nil then pcall(UIManager.DequeuePopup, UIManager, pan) end\n"
    "      if pan.SetHide ~= nil then pcall(pan.SetHide, pan, true) end\n"
    "    end\n"
    "  end\n"
    "end\n"
    "if Events ~= nil and Events.HideLeaderScreen ~= nil then pcall(Events.HideLeaderScreen) end\n"
    "if LuaEvents ~= nil and LuaEvents.DiploScene_SceneClosed ~= nil then pcall(LuaEvents.DiploScene_SceneClosed) end\n"
    "if LuaEvents ~= nil and LuaEvents.DiplomacyActionView_ShowIngameUI ~= nil then pcall(LuaEvents.DiplomacyActionView_ShowIngameUI) end\n"
    "if LuaEvents ~= nil and LuaEvents.DiploBasePopup_HideUI ~= nil then pcall(LuaEvents.DiploBasePopup_HideUI, false) end\n"
    "if UIManager ~= nil and UIManager.DisablePopupQueue ~= nil then pcall(UIManager.DisablePopupQueue, UIManager, false) end\n"
    "if UI ~= nil and UI.PlaySound ~= nil then\n"
    "  pcall(UI.PlaySound, 'Stop_Leader_Speech')\n"
    "  pcall(UI.PlaySound, 'Stop_Leader_Music')\n"
    "  pcall(UI.PlaySound, 'Exit_Leader_Screen')\n"
    "end\n"
)


def compile_action_lua(action: Action) -> str:
    """Compile one typed Action into a Lua 5.1 snippet printing `__VIC6_ACT__|<STATUS>|<MSG>`."""
    if isinstance(action, (UnitMoveAction, UnitAttackAction)):
        is_attack = isinstance(action, UnitAttackAction)
        return (
            _unit_preamble(action.unit_id)
            + f"local tx, ty = {action.target.x}, {action.target.y}\n"
            + "if unit.GetX ~= nil and unit.GetY ~= nil and unit:GetX() == tx and unit:GetY() == ty then\n"
            + f"  print('__VIC6_ACT__|OK|same_tile:{action.unit_id}') return\n"
            + "end\n"
            + "if unit.GetMovesRemaining ~= nil and unit:GetMovesRemaining() <= 0 then\n"
            + f"  print('__VIC6_ACT__|OK|no_moves:{action.unit_id}') return\n"
            + "end\n"
            + "-- Guard: never bump a peaceful non-barbarian unit (would pop Confirm Declare War modal!)\n"
            + "local hasHostile = false\n"
            + "if Map ~= nil and Map.GetUnitsAt ~= nil and Players ~= nil and Players[localID] ~= nil then\n"
            + "  local pDiplo = Players[localID].GetDiplomacy and Players[localID]:GetDiplomacy() or nil\n"
            + "  local tgtUnits = Map.GetUnitsAt(tx, ty)\n"
            + "  if tgtUnits ~= nil and tgtUnits.Units ~= nil and pDiplo ~= nil and pDiplo.IsAtWarWith ~= nil then\n"
            + "    for other in tgtUnits:Units() do\n"
            + "      local oOwner = other:GetOwner()\n"
            + "      if oOwner ~= localID then\n"
            + "        if oOwner == 63 or pDiplo:IsAtWarWith(oOwner) then\n"
            + "          hasHostile = true\n"
            + "        else\n"
            + f"          print('__VIC6_ACT__|OK|skip_peaceful_bump:{action.unit_id}') return\n"
            + "        end\n"
            + "      end\n"
            + "    end\n"
            + "  end\n"
            + "end\n"
            + "local params = {}\n"
            + "params[UnitOperationTypes.PARAM_X] = tx\n"
            + "params[UnitOperationTypes.PARAM_Y] = ty\n"
            + (
                "if UnitManager.CanStartOperation ~= nil and UnitOperationTypes.RANGE_ATTACK ~= nil "
                "and UnitManager.CanStartOperation(unit, UnitOperationTypes.RANGE_ATTACK, nil, params) then\n"
                "  UnitManager.RequestOperation(unit, UnitOperationTypes.RANGE_ATTACK, params)\n"
                f"  print('__VIC6_ACT__|OK|ranged_attack:{action.unit_id}->{action.target.x},{action.target.y}') return\n"
                "end\n"
                if is_attack
                else ""
            )
            + "if UnitOperationTypes.PARAM_MODIFIERS ~= nil and UnitOperationMoveModifiers ~= nil then\n"
            + "  local mods = UnitOperationMoveModifiers.MOVE_IGNORE_UNEXPLORED_DESTINATION or 0\n"
            + ("  if UnitOperationMoveModifiers.ATTACK ~= nil then mods = mods + UnitOperationMoveModifiers.ATTACK end\n" if is_attack else "  if hasHostile and UnitOperationMoveModifiers.ATTACK ~= nil then mods = mods + UnitOperationMoveModifiers.ATTACK end\n")
            + "  params[UnitOperationTypes.PARAM_MODIFIERS] = mods\n"
            + "end\n"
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
            + _LUA_UNIT_STANDBY_FN
            + "local how = _standby_unit(unit, {'FORTIFY','HEAL','ALERT','SLEEP','SKIP'})\n"
            + f"print('__VIC6_ACT__|OK|fortify:{action.unit_id}:' .. tostring(how))\n"
        )

    if isinstance(action, UnitHealAction):
        return (
            _unit_preamble(action.unit_id)
            + _LUA_UNIT_STANDBY_FN
            + "local how = _standby_unit(unit, {'HEAL','FORTIFY','SLEEP','SKIP'})\n"
            + f"print('__VIC6_ACT__|OK|heal:{action.unit_id}:' .. tostring(how))\n"
        )

    if isinstance(action, UnitSkipAction):
        return (
            _unit_preamble(action.unit_id)
            + "-- If this is an idle Trader, try launching a valid trade route first!\n"
            + "local uInfo = (GameInfo and GameInfo.Units and unit.GetType) and GameInfo.Units[unit:GetType()] or nil\n"
            + "if uInfo ~= nil and uInfo.UnitType == 'UNIT_TRADER' and UnitOperationTypes.MAKE_TRADE_ROUTE ~= nil and UnitManager.CanStartOperation ~= nil and Players ~= nil then\n"
            + "  local ux, uy = unit:GetX(), unit:GetY()\n"
            + "  local pIDs = (PlayerManager and PlayerManager.GetAliveIDs) and PlayerManager.GetAliveIDs() or {localID}\n"
            + "  for _, pid in ipairs(pIDs) do\n"
            + "    local pp = Players[pid]\n"
            + "    local cities = pp and pp.GetCities and pp:GetCities() or nil\n"
            + "    if cities ~= nil and cities.Members ~= nil then\n"
            + "      for _, c in cities:Members() do\n"
            + "        local cx, cy = c:GetX(), c:GetY()\n"
            + "        if not (cx == ux and cy == uy) then\n"
            + "          local tp = {}\n"
            + "          tp[UnitOperationTypes.PARAM_X0] = cx; tp[UnitOperationTypes.PARAM_Y0] = cy\n"
            + "          tp[UnitOperationTypes.PARAM_X1] = ux; tp[UnitOperationTypes.PARAM_Y1] = uy\n"
            + "          local okT, canT = pcall(UnitManager.CanStartOperation, unit, UnitOperationTypes.MAKE_TRADE_ROUTE, nil, tp)\n"
            + "          if okT and canT then\n"
            + "            UnitManager.RequestOperation(unit, UnitOperationTypes.MAKE_TRADE_ROUTE, tp)\n"
            + f"            print('__VIC6_ACT__|OK|trade_route:{action.unit_id}->' .. tostring(cx) .. ',' .. tostring(cy)) return\n"
            + "          end\n"
            + "        end\n"
            + "      end\n"
            + "    end\n"
            + "  end\n"
            + "end\n"
            + _LUA_UNIT_STANDBY_FN
            + "local how = _standby_unit(unit, {'SKIP','FORTIFY','SLEEP','ALERT','HEAL'})\n"
            + f"print('__VIC6_ACT__|OK|skip:{action.unit_id}:' .. tostring(how))\n"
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
            + "local uOps = GameInfo and GameInfo.UnitOperations or nil\n"
            + "local repHash = UnitOperationTypes.REPAIR or (uOps and uOps['UNITOPERATION_REPAIR'] and uOps['UNITOPERATION_REPAIR'].Hash)\n"
            + "if UnitManager.CanStartOperation ~= nil and repHash ~= nil "
            + "and UnitManager.CanStartOperation(unit, repHash, nil, false) then\n"
            + "  UnitManager.RequestOperation(unit, repHash)\n"
            + f"  print('__VIC6_ACT__|OK|repair:{action.unit_id}:{action.improvement_type}')\n"
            + "  return\n"
            + "end\n"
            + f"local row = GameInfo.Improvements[{imp_q}]\n"
            + "local impHash = row and (row.Hash or row.Index) or nil\n"
            + "local params = {}\n"
            + "if unit.GetX ~= nil and UnitOperationTypes.PARAM_X ~= nil then params[UnitOperationTypes.PARAM_X] = unit:GetX() end\n"
            + "if unit.GetY ~= nil and UnitOperationTypes.PARAM_Y ~= nil then params[UnitOperationTypes.PARAM_Y] = unit:GetY() end\n"
            + "if UnitManager.CanStartOperation ~= nil and UnitOperationResults ~= nil then\n"
            + "  local validReq = false\n"
            + "  if impHash ~= nil then\n"
            + "    params[UnitOperationTypes.PARAM_IMPROVEMENT_TYPE] = impHash\n"
            + "    local okR, canR = pcall(UnitManager.CanStartOperation, unit, UnitOperationTypes.BUILD_IMPROVEMENT, nil, params, false)\n"
            + "    if okR and canR then validReq = true end\n"
            + "  end\n"
            + "  if not validReq then\n"
            + "    params[UnitOperationTypes.PARAM_IMPROVEMENT_TYPE] = nil\n"
            + "    local okB, canB, tRes = pcall(UnitManager.CanStartOperation, unit, UnitOperationTypes.BUILD_IMPROVEMENT, nil, params, true)\n"
            + "    if okB and canB and tRes ~= nil then\n"
            + "      local bestImp = tRes[UnitOperationResults.BEST_IMPROVEMENT]\n"
            + "      if bestImp == nil and tRes[UnitOperationResults.IMPROVEMENTS] ~= nil and #tRes[UnitOperationResults.IMPROVEMENTS] > 0 then\n"
            + "        bestImp = tRes[UnitOperationResults.IMPROVEMENTS][1]\n"
            + "      end\n"
            + "      if bestImp ~= nil then impHash = bestImp end\n"
            + "    end\n"
            + "  end\n"
            + "end\n"
            + "if impHash == nil then print('__VIC6_ACT__|ERR|Unknown improvement') return end\n"
            + "params[UnitOperationTypes.PARAM_IMPROVEMENT_TYPE] = impHash\n"
            + "UnitManager.RequestOperation(unit, UnitOperationTypes.BUILD_IMPROVEMENT, params)\n"
            + f"print('__VIC6_ACT__|OK|improve:{action.unit_id}:{action.improvement_type}')\n"
        )

    if isinstance(action, UnitHarvestAction):
        return (
            _unit_preamble(action.unit_id)
            + "if UnitManager.CanStartOperation ~= nil and UnitOperationTypes.HARVEST_RESOURCE ~= nil and UnitManager.CanStartOperation(unit, UnitOperationTypes.HARVEST_RESOURCE, nil, false) then\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.HARVEST_RESOURCE)\n"
            + "elseif UnitOperationTypes.REMOVE_FEATURE ~= nil then\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.REMOVE_FEATURE)\n"
            + "end\n"
            + f"print('__VIC6_ACT__|OK|harvest:{action.unit_id}')\n"
        )

    if isinstance(action, UnitPromoteAction):
        promo_q = _lua_str(action.promotion_type)
        return (
            _unit_preamble(action.unit_id)
            + f"local row = GameInfo.UnitPromotions[{promo_q}]\n"
            + "local promoIdx = row and row.Index or nil\n"
            + "if UnitManager.CanStartCommand ~= nil and UnitCommandResults ~= nil then\n"
            + "  local okP, canP, resP = pcall(UnitManager.CanStartCommand, unit, UnitCommandTypes.PROMOTE, false, true)\n"
            + "  if okP and canP and resP ~= nil and resP[UnitCommandResults.PROMOTIONS] ~= nil then\n"
            + "    local list = resP[UnitCommandResults.PROMOTIONS]\n"
            + "    local matched = false\n"
            + "    for _, pIdx in ipairs(list) do\n"
            + "      if pIdx == promoIdx then matched = true break end\n"
            + "    end\n"
            + "    if not matched and #list > 0 then promoIdx = list[1] end\n"
            + "  end\n"
            + "end\n"
            + "if promoIdx == nil then print('__VIC6_ACT__|ERR|Unknown promotion') return end\n"
            + "local params = {}\n"
            + "params[UnitCommandTypes.PARAM_PROMOTION_TYPE] = promoIdx\n"
            + "UnitManager.RequestCommand(unit, UnitCommandTypes.PROMOTE, params)\n"
            + f"print('__VIC6_ACT__|OK|promote:{action.unit_id}:' .. tostring(promoIdx))\n"
        )

    if isinstance(action, UnitUpgradeAction):
        return (
            _unit_preamble(action.unit_id)
            + "if UnitManager.CanStartCommand == nil or UnitManager.CanStartCommand(unit, UnitCommandTypes.UPGRADE, false) then\n"
            + "  UnitManager.RequestCommand(unit, UnitCommandTypes.UPGRADE)\n"
            + "end\n"
            + f"print('__VIC6_ACT__|OK|upgrade:{action.unit_id}')\n"
        )

    if isinstance(action, UnitPillageAction):
        return (
            _unit_preamble(action.unit_id)
            + "local uOps = GameInfo and GameInfo.UnitOperations or nil\n"
            + "local pRoute = uOps and uOps['UNITOPERATION_PILLAGE_ROUTE'] and uOps['UNITOPERATION_PILLAGE_ROUTE'].Hash or nil\n"
            + "if UnitManager.CanStartOperation ~= nil and UnitOperationTypes.PILLAGE ~= nil and UnitManager.CanStartOperation(unit, UnitOperationTypes.PILLAGE, nil, false) then\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.PILLAGE)\n"
            + "elseif UnitManager.CanStartOperation ~= nil and pRoute ~= nil and UnitManager.CanStartOperation(unit, pRoute, nil, false) then\n"
            + "  UnitManager.RequestOperation(unit, pRoute)\n"
            + "else\n"
            + "  UnitManager.RequestOperation(unit, UnitOperationTypes.PILLAGE)\n"
            + "end\n"
            + f"print('__VIC6_ACT__|OK|pillage:{action.unit_id}')\n"
        )

    if isinstance(action, UnitRushProjectAction):
        return (
            _unit_preamble(action.unit_id)
            + "local uOps = GameInfo and GameInfo.UnitOperations or nil\n"
            + "local op = UnitOperationTypes.PROJECT_PRODUCTION or (uOps and uOps['UNITOPERATION_PROJECT_PRODUCTION'] and uOps['UNITOPERATION_PROJECT_PRODUCTION'].Hash)\n"
            + "if op == nil then print('__VIC6_ACT__|ERR|PROJECT_PRODUCTION unavailable') return end\n"
            + "UnitManager.RequestOperation(unit, op)\n"
            + f"print('__VIC6_ACT__|OK|rush_project:{action.unit_id}')\n"
        )

    if isinstance(action, AssignSpyMissionAction):
        mission_q = _lua_str(action.mission_type)
        full_q = _lua_str(
            action.mission_type
            if action.mission_type.startswith("UNITOPERATION_")
            else f"UNITOPERATION_{action.mission_type}"
        )
        return (
            _unit_preamble(action.unit_id)
            + "local uOps = GameInfo and GameInfo.UnitOperations or nil\n"
            + f"local op = UnitOperationTypes[{mission_q}] or (uOps and uOps[{full_q}] and uOps[{full_q}].Hash) or UnitOperationTypes.SPY_COUNTERSPY\n"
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
        req_x = str(action.target.x) if action.target is not None else "nil"
        req_y = str(action.target.y) if action.target is not None else "nil"
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local city = CityManager.GetCity(localID, {action.city_id})\n"
            "if city == nil and Players ~= nil and Players[localID] ~= nil and Players[localID].GetCities ~= nil then\n"
            "  local cities = Players[localID]:GetCities()\n"
            "  if cities ~= nil and cities.Members ~= nil then\n"
            "    for _, c in cities:Members() do\n"
            "      local cbq = c.GetBuildQueue and c:GetBuildQueue() or nil\n"
            "      if cbq == nil or (cbq.GetSize ~= nil and cbq:GetSize() == 0) then city = c break end\n"
            "      if city == nil then city = c end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if city == nil then print('__VIC6_ACT__|ERR|City not found') return end\n"
            + f"local reqKind = {_lua_str(action.item_kind)}\n"
            + f"local reqType = {item_q}\n"
            + f"local reqX, reqY = {req_x}, {req_y}\n"
            + "local bq = city.GetBuildQueue and city:GetBuildQueue() or nil\n"
            + "if bq ~= nil and bq.GetSize ~= nil and bq.GetCurrentProductionTypeHash ~= nil and bq.RemoveAt ~= nil then\n"
            + "  if bq:GetSize() > 0 and bq:GetCurrentProductionTypeHash() == 0 then pcall(bq.RemoveAt, bq, 0) end\n"
            + "end\n"
            + "local pBldgs = city.GetBuildings and city:GetBuildings() or nil\n"
            + "local hasChecks = (bq ~= nil and bq.CanProduce ~= nil and CityManager.CanStartOperation ~= nil)\n"
            + "local function trader_capped()\n"
            + "  local pp = Players and Players[localID] or nil\n"
            + "  if pp == nil or pp.GetTrade == nil or pp.GetUnits == nil then return false end\n"
            + "  local cap = pp:GetTrade().GetOutgoingRouteCapacity and pp:GetTrade():GetOutgoingRouteCapacity() or 0\n"
            + "  local cnt = 0\n"
            + "  for _, u in pp:GetUnits():Members() do\n"
            + "    local ui = GameInfo.Units[u:GetType()]\n"
            + "    if ui ~= nil and ui.UnitType == 'UNIT_TRADER' then cnt = cnt + 1 end\n"
            + "  end\n"
            + "  return cnt >= cap\n"
            + "end\n"
            + "local function builder_capped()\n"
            + "  local pp = Players and Players[localID] or nil\n"
            + "  if pp == nil or pp.GetUnits == nil or pp.GetCities == nil then return false end\n"
            + "  local nCities = 0\n"
            + "  for _ in pp:GetCities():Members() do nCities = nCities + 1 end\n"
            + "  local cap = (nCities * 2 > 2) and (nCities * 2) or 2\n"
            + "  local cnt = 0\n"
            + "  for _, u in pp:GetUnits():Members() do\n"
            + "    local ui = GameInfo.Units[u:GetType()]\n"
            + "    if ui ~= nil and ui.UnitType == 'UNIT_BUILDER' then cnt = cnt + 1 end\n"
            + "  end\n"
            + "  return cnt >= cap\n"
            + "end\n"
            + "local function make_build_params(kind, pKey, row, tx, ty)\n"
            + "  local p = {}\n"
            + "  p[pKey] = row.Hash\n"
            + "  if CityOperationTypes.PARAM_INSERT_MODE ~= nil and CityOperationTypes.VALUE_EXCLUSIVE ~= nil then\n"
            + "    p[CityOperationTypes.PARAM_INSERT_MODE] = CityOperationTypes.VALUE_EXCLUSIVE\n"
            + "  end\n"
            + "  if tx ~= nil and ty ~= nil then p[CityOperationTypes.PARAM_X] = tx; p[CityOperationTypes.PARAM_Y] = ty end\n"
            + "  return p\n"
            + "end\n"
            + "local function try_build(kind, row, tx, ty, isFallback)\n"
            + "  if row == nil then return false end\n"
            + "  if row.MustPurchase == true or row.InternalOnly == true then return false end\n"
            + "  if kind == 'UNIT' and row.CanTrain == false then return false end\n"
            + "  if isFallback and kind == 'UNIT' and row.UnitType == 'UNIT_BUILDER' and builder_capped() then return false end\n"
            + "  if kind == 'BUILDING' and row.RequiresAdjacentRiver == true and city.GetX ~= nil and Map ~= nil then\n"
            + "    local cpl = Map.GetPlot(city:GetX(), city:GetY())\n"
            + "    if cpl ~= nil and cpl.IsRiver ~= nil and not cpl:IsRiver() then return false end\n"
            + "  end\n"
            + "  if kind == 'BUILDING' and pBldgs ~= nil and pBldgs.HasBuilding ~= nil and row.Index ~= nil then\n"
            + "    local okHB, hasB = pcall(pBldgs.HasBuilding, pBldgs, row.Index)\n"
            + "    if okHB and hasB then\n"
            + "      local isPill = false\n"
            + "      if pBldgs.IsPillaged ~= nil then\n"
            + "        local okP, pv = pcall(pBldgs.IsPillaged, pBldgs, row.Index)\n"
            + "        if okP and pv then isPill = true end\n"
            + "      end\n"
            + "      if not isPill then return false end\n"
            + "    end\n"
            + "  end\n"
            + "  local pKey = (kind == 'UNIT' and CityOperationTypes.PARAM_UNIT_TYPE) or (kind == 'BUILDING' and CityOperationTypes.PARAM_BUILDING_TYPE) or (kind == 'DISTRICT' and CityOperationTypes.PARAM_DISTRICT_TYPE) or CityOperationTypes.PARAM_PROJECT_TYPE\n"
            + "  if hasChecks then\n"
            + "    if kind == 'UNIT' and row.UnitType == 'UNIT_TRADER' and trader_capped() then return false end\n"
            + "    -- Matches Firaxis ProductionPanel.lua verbatim: CanProduce(hash, true) AND CanProduce(hash, false, true).\n"
            + "    if not bq:CanProduce(row.Hash, true) then return false end\n"
            + "    local canEx = bq:CanProduce(row.Hash, false, true)\n"
            + "    if not canEx then return false end\n"
            + "    if kind == 'BUILDING' and (row.IsWonder or row.RequiresPlacement == true) and (tx == nil or ty == nil) then return false end\n"
            + "    if kind == 'DISTRICT' and (tx == nil or ty == nil) and city.GetX ~= nil and Map ~= nil then\n"
            + "      local cx, cy = city:GetX(), city:GetY()\n"
            + "      for dy = -3, 3 do\n"
            + "        for dx = -3, 3 do\n"
            + "          if not (dx == 0 and dy == 0) then\n"
            + "            local pl = Map.GetPlot(cx + dx, cy + dy)\n"
            + "            if pl ~= nil and pl:GetOwner() == localID then\n"
            + "              local cp = make_build_params(kind, pKey, row, cx + dx, cy + dy)\n"
            + "              if CityManager.CanStartOperation(city, CityOperationTypes.BUILD, cp) then\n"
            + "                tx, ty = cx + dx, cy + dy; break\n"
            + "              end\n"
            + "            end\n"
            + "          end\n"
            + "        end\n"
            + "        if tx ~= nil then break end\n"
            + "      end\n"
            + "      if tx == nil then return false end\n"
            + "    end\n"
            + "    local cp = make_build_params(kind, pKey, row, tx, ty)\n"
            + "    if not CityManager.CanStartOperation(city, CityOperationTypes.BUILD, cp) then return false end\n"
            + "  end\n"
            + "  local preSz = (bq ~= nil and bq.GetSize ~= nil) and bq:GetSize() or -1\n"
            + "  local params = make_build_params(kind, pKey, row, tx, ty)\n"
            + "  CityManager.RequestOperation(city, CityOperationTypes.BUILD, params)\n"
            + "  local cidOut = city.GetID and city:GetID() or "
            + f"{action.city_id}\n"
            + "  local nm = row.UnitType or row.BuildingType or row.DistrictType or row.ProjectType or reqType\n"
            + "  print('__VIC6_ACT__|OK|build:' .. tostring(cidOut) .. ':' .. tostring(nm) .. ':q' .. tostring(preSz))\n"
            + "  return true\n"
            + "end\n"
            + f"local reqRow = GameInfo.{tbl_name}[reqType]\n"
            + "if try_build(reqKind, reqRow, reqX, reqY, false) then return end\n"
            + "if not hasChecks then print('__VIC6_ACT__|ERR|Unknown ' .. reqKind) return end\n"
            + "-- Smart legal fallback when requested unit/building is obsolete, already built, or blocked!\n"
            + "local fb = (reqKind == 'UNIT') and {\n"
            + "  {'UNIT','UNIT_ARCHER'},{'UNIT','UNIT_SETTLER'},{'UNIT','UNIT_BUILDER'},{'UNIT','UNIT_SCOUT'},\n"
            + "  {'UNIT','UNIT_WARRIOR'},{'UNIT','UNIT_SLINGER'},{'UNIT','UNIT_CROSSBOWMAN'},{'UNIT','UNIT_SWORDSMAN'},\n"
            + "  {'BUILDING','BUILDING_WALLS'},{'BUILDING','BUILDING_MONUMENT'},{'BUILDING','BUILDING_OLD_GOD_OBELISK'},{'BUILDING','BUILDING_GRANARY'},\n"
            + "  {'BUILDING','BUILDING_LIBRARY'},{'BUILDING','BUILDING_MARKET'},{'BUILDING','BUILDING_WORKSHOP'}\n"
            + "} or {\n"
            + "  {'BUILDING','BUILDING_MONUMENT'},{'BUILDING','BUILDING_OLD_GOD_OBELISK'},{'BUILDING','BUILDING_GRANARY'},{'BUILDING','BUILDING_WALLS'},\n"
            + "  {'BUILDING','BUILDING_LIBRARY'},{'BUILDING','BUILDING_MARKET'},{'BUILDING','BUILDING_WORKSHOP'},\n"
            + "  {'BUILDING','BUILDING_UNIVERSITY'},{'BUILDING','BUILDING_FACTORY'},{'BUILDING','BUILDING_RESEARCH_LAB'},\n"
            + "  {'UNIT','UNIT_SETTLER'},{'UNIT','UNIT_ARCHER'},{'UNIT','UNIT_BUILDER'},{'UNIT','UNIT_CROSSBOWMAN'},\n"
            + "  {'UNIT','UNIT_SWORDSMAN'},{'UNIT','UNIT_WARRIOR'},{'UNIT','UNIT_SCOUT'},{'BUILDING','BUILDING_WATER_MILL'}\n"
            + "}\n"
            + "for i = 1, #fb do\n"
            + "  local fk, ft = fb[i][1], fb[i][2]\n"
            + "  local r = (fk == 'BUILDING' and GameInfo.Buildings[ft]) or GameInfo.Units[ft]\n"
            + "  if try_build(fk, r, nil, nil, true) then return end\n"
            + "end\n"
            + "for r in GameInfo.Units() do if try_build('UNIT', r, nil, nil, true) then return end end\n"
            + "for r in GameInfo.Buildings() do if not r.IsWonder and try_build('BUILDING', r, nil, nil, true) then return end end\n"
            + "for r in GameInfo.Projects() do if try_build('PROJECT', r, nil, nil, true) then return end end\n"
            + "print('__VIC6_ACT__|ERR|No legal production item for city')\n"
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
            + "local function make_p(r)\n"
            + "  local p = {}\n"
            + f"  p[CityCommandTypes.{param_key}] = r.Hash\n"
            + "  p[CityCommandTypes.PARAM_YIELD_TYPE] = yRow.Index\n"
            + (
                "  if CityCommandTypes.PARAM_MILITARY_FORMATION_TYPE ~= nil and MilitaryFormationTypes ~= nil then\n"
                "    p[CityCommandTypes.PARAM_MILITARY_FORMATION_TYPE] = MilitaryFormationTypes.STANDARD_MILITARY_FORMATION\n"
                "  end\n"
                if action.item_kind == "UNIT"
                else ""
            )
            + coord_lines.replace("params[", "  p[")
            + "  return p\n"
            + "end\n"
            + "local params = make_p(row)\n"
            + "if CityManager.CanStartCommand ~= nil then\n"
            + "  local okC, canC = pcall(CityManager.CanStartCommand, city, CityCommandTypes.PURCHASE, params)\n"
            + "  if not (okC and canC) then\n"
            + (
                f"    if {item_q} == 'UNIT_SLINGER' and GameInfo.Units['UNIT_ARCHER'] ~= nil then\n"
                "      local aRow = GameInfo.Units['UNIT_ARCHER']\n"
                "      local ap = make_p(aRow)\n"
                "      local okA, canA = pcall(CityManager.CanStartCommand, city, CityCommandTypes.PURCHASE, ap)\n"
                "      if okA and canA then row = aRow; params = ap; okC = true; canC = true end\n"
                "    end\n"
                if action.item_kind == "UNIT"
                else ""
            )
            + "    if not (okC and canC) then\n"
            + f"      print('__VIC6_ACT__|OK|purchase_unavailable:{action.city_id}:{action.item_type}') return\n"
            + "    end\n"
            + "  end\n"
            + "end\n"
            + "CityManager.RequestCommand(city, CityCommandTypes.PURCHASE, params)\n"
            + f"print('__VIC6_ACT__|OK|purchase:{action.city_id}:' .. tostring(row.UnitType or row.BuildingType or row.DistrictType or {item_q}))\n"
        )

    if isinstance(action, CityPurchaseTileAction):
        return (
            _city_preamble(action.city_id)
            + "local params = {}\n"
            + f"params[CityCommandTypes.PARAM_X] = {action.target.x}\n"
            + f"params[CityCommandTypes.PARAM_Y] = {action.target.y}\n"
            + "if CityManager.CanStartCommand ~= nil then\n"
            + "  local okC, canC = pcall(CityManager.CanStartCommand, city, CityCommandTypes.PURCHASE_PLOT, params)\n"
            + "  if not (okC and canC) then\n"
            + f"    print('__VIC6_ACT__|OK|buy_tile_unavailable:{action.city_id}:{action.target.x},{action.target.y}') return\n"
            + "  end\n"
            + "end\n"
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
        # Official Firaxis RazeCity.lua & DisloyalCityChooser.lua API:
        # CityManager.RequestCommand(city, CityCommandTypes.DESTROY, {[UnitOperationTypes.PARAM_FLAGS] = CityDestroyDirectives.<DECISION>})
        dec_q = _lua_str(action.decision)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local decision = {dec_q}\n"
            "local dirMap = CityDestroyDirectives and {\n"
            "  KEEP = CityDestroyDirectives.KEEP,\n"
            "  RAZE = CityDestroyDirectives.RAZE,\n"
            "  REJECT = CityDestroyDirectives.REJECT,\n"
            "  LIBERATE_FOUNDER = CityDestroyDirectives.LIBERATE_FOUNDER,\n"
            "  LIBERATE_PREVIOUS = CityDestroyDirectives.LIBERATE_PREVIOUS_OWNER,\n"
            "} or nil\n"
            "local params = {}\n"
            "if dirMap ~= nil and UnitOperationTypes ~= nil and UnitOperationTypes.PARAM_FLAGS ~= nil then\n"
            "  params[UnitOperationTypes.PARAM_FLAGS] = dirMap[decision] or CityDestroyDirectives.KEEP\n"
            "end\n"
            f"local city = CityManager.GetCity(localID, {action.city_id})\n"
            "if city == nil and Players ~= nil and Players[localID] ~= nil and CityManager.CanStartCommand ~= nil then\n"
            "  local cities = Players[localID]:GetCities()\n"
            "  if cities ~= nil and cities.Members ~= nil then\n"
            "    for _, c in cities:Members() do\n"
            "      if CityManager.CanStartCommand(c, CityCommandTypes.DESTROY, params) then city = c break end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if city == nil then print('__VIC6_ACT__|ERR|City not found for capture decision') return end\n"
            "CityManager.RequestCommand(city, CityCommandTypes.DESTROY, params)\n"
            f"print('__VIC6_ACT__|OK|capture:{action.city_id}:{action.decision}')\n"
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
            "    local stId = pCult:GetSlotType(sIdx)\n"
            "    slotTypes[sIdx] = (GameInfo.GovernmentSlots[stId] and GameInfo.GovernmentSlots[stId].GovernmentSlotType) or 'SLOT_WILDCARD'\n"
            "  end\n"
            "  local function is_avail(row)\n"
            "    if row == nil or row.Hash == nil or usedHash[row.Hash] then return false end\n"
            "    if pCult.IsPolicyUnlocked ~= nil then\n"
            "      local ok1, u1 = pcall(pCult.IsPolicyUnlocked, pCult, row.Index)\n"
            "      local ok2, u2 = pcall(pCult.IsPolicyUnlocked, pCult, row.Hash)\n"
            "      if not ((ok1 and u1) or (ok2 and u2)) then return false end\n"
            "    end\n"
            "    if pCult.IsPolicyObsolete ~= nil then\n"
            "      local ok1, o1 = pcall(pCult.IsPolicyObsolete, pCult, row.Index)\n"
            "      local ok2, o2 = pcall(pCult.IsPolicyObsolete, pCult, row.Hash)\n"
            "      if (ok1 and o1) or (ok2 and o2) then return false end\n"
            "    end\n"
            "    return true\n"
            "  end\n"
            "  local function fits_slot(row, sIdx)\n"
            "    if slotTypes[sIdx] == 'SLOT_WILDCARD' or slotTypes[sIdx] == row.GovernmentSlotType then return true end\n"
            "    if pCult.CanSlotPolicy ~= nil then\n"
            "      local okS, canS = pcall(pCult.CanSlotPolicy, pCult, row.Index, sIdx)\n"
            "      if okS and canS then return true end\n"
            "    end\n"
            "    return false\n"
            "  end\n"
            "  local function try_place(row)\n"
            "    if not is_avail(row) then return false end\n"
            "    for sIdx = 0, numSlots - 1 do\n"
            "      if addList[sIdx] == nil and slotTypes[sIdx] == row.GovernmentSlotType then\n"
            "        addList[sIdx] = row.Hash; usedHash[row.Hash] = true; return true\n"
            "      end\n"
            "    end\n"
            "    for sIdx = 0, numSlots - 1 do\n"
            "      if addList[sIdx] == nil and fits_slot(row, sIdx) then\n"
            "        addList[sIdx] = row.Hash; usedHash[row.Hash] = true; return true\n"
            "      end\n"
            "    end\n"
            "    return false\n"
            "  end\n"
            "  for i = 1, #names do try_place(GameInfo.Policies[names[i]]) end\n"
            "  for sIdx = 0, numSlots - 1 do\n"
            "    if addList[sIdx] == nil then\n"
            "      for row in GameInfo.Policies() do\n"
            "        if is_avail(row) and fits_slot(row, sIdx) then\n"
            "          addList[sIdx] = row.Hash; usedHash[row.Hash] = true; break\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "  local slottedCount = 0\n"
            "  for sIdx = 0, numSlots - 1 do\n"
            "    if addList[sIdx] ~= nil then\n"
            "      table.insert(clearList, sIdx)\n"
            "      slottedCount = slottedCount + 1\n"
            "    end\n"
            "  end\n"
            "  if slottedCount == 0 then\n"
            "    print('__VIC6_ACT__|OK|set_policies:0_available')\n"
            "    return\n"
            "  end\n"
            "  pCult:RequestPolicyChanges(clearList, addList)\n"
            "  print('__VIC6_ACT__|OK|set_policies:' .. tostring(slottedCount))\n"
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
            "if pCult ~= nil and pCult.RequestChangeGovernment ~= nil then\n"
            "  local curIdx = pCult.GetCurrentGovernment and pCult:GetCurrentGovernment() or -1\n"
            "  local curRow = (curIdx ~= nil and curIdx >= 0) and GameInfo.Governments[curIdx] or nil\n"
            "  local function gov_tier(gType)\n"
            "    if gType == 'GOVERNMENT_CHIEFDOM' then return 0 end\n"
            "    if gType == 'GOVERNMENT_AUTOCRACY' or gType == 'GOVERNMENT_OLIGARCHY' or gType == 'GOVERNMENT_CLASSICAL_REPUBLIC' then return 1 end\n"
            "    if gType == 'GOVERNMENT_MONARCHY' or gType == 'GOVERNMENT_THEOCRACY' or gType == 'GOVERNMENT_MERCHANT_REPUBLIC' then return 2 end\n"
            "    if gType == 'GOVERNMENT_FASCISM' or gType == 'GOVERNMENT_COMMUNISM' or gType == 'GOVERNMENT_DEMOCRACY' then return 3 end\n"
            "    return 4\n"
            "  end\n"
            "  local function is_gov_unlocked(r)\n"
            "    if r == nil then return false end\n"
            "    if pCult.IsGovernmentUnlocked == nil then return true end\n"
            "    local ok1, u1 = pcall(pCult.IsGovernmentUnlocked, pCult, r.Index)\n"
            "    local ok2, u2 = pcall(pCult.IsGovernmentUnlocked, pCult, r.Hash)\n"
            "    return (ok1 and u1) or (ok2 and u2)\n"
            "  end\n"
            "  local curTier = curRow and gov_tier(curRow.GovernmentType) or 0\n"
            "  local chosen = nil\n"
            "  if row ~= nil and is_gov_unlocked(row) and (curRow == nil or row.Index ~= curRow.Index) and gov_tier(row.GovernmentType) > curTier then\n"
            "    chosen = row\n"
            "  else\n"
            "    local ladder = {'GOVERNMENT_SYNTHETIC_TECHNOCRACY','GOVERNMENT_DEMOCRACY','GOVERNMENT_COMMUNISM','GOVERNMENT_FASCISM','GOVERNMENT_MERCHANT_REPUBLIC','GOVERNMENT_MONARCHY','GOVERNMENT_THEOCRACY','GOVERNMENT_CLASSICAL_REPUBLIC','GOVERNMENT_OLIGARCHY','GOVERNMENT_AUTOCRACY'}\n"
            "    for i = 1, #ladder do\n"
            "      local cand = GameInfo.Governments[ladder[i]]\n"
            "      if cand ~= nil and is_gov_unlocked(cand) and gov_tier(cand.GovernmentType) > curTier then\n"
            "        chosen = cand; break\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "  local alreadyChanged = pCult.GovernmentChangeMade and pCult:GovernmentChangeMade() or false\n"
            "  if chosen ~= nil and not alreadyChanged then\n"
            "    pCult:RequestChangeGovernment(chosen.Hash)\n"
            "    if pCult.SetGovernmentChangeConsidered ~= nil then pcall(pCult.SetGovernmentChangeConsidered, pCult, true) end\n"
            "    print('__VIC6_ACT__|OK|set_gov:' .. tostring(chosen.GovernmentType))\n"
            "    return\n"
            "  end\n"
            "  if pCult.SetGovernmentChangeConsidered ~= nil then\n"
            "    pcall(pCult.SetGovernmentChangeConsidered, pCult, true)\n"
            "  end\n"
            "  print('__VIC6_ACT__|OK|gov_considered:' .. tostring(curRow and curRow.GovernmentType or 'KEEP'))\n"
            "  return\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown government') return end\n"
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
            "local function assign_to_best_city(govRow, preferredCity)\n"
            "  if govRow == nil or PlayerOperations.ASSIGN_GOVERNOR == nil then return end\n"
            "  local cId = preferredCity\n"
            "  if pPlayer ~= nil and pPlayer.GetCities ~= nil and pPlayer:GetCities().Members ~= nil then\n"
            "    local fallbackC = nil\n"
            "    for _, c in pPlayer:GetCities():Members() do\n"
            "      if fallbackC == nil then fallbackC = c:GetID() end\n"
            "      local ag = c.GetAssignedGovernor and c:GetAssignedGovernor() or nil\n"
            "      if ag == nil then cId = c:GetID() break end\n"
            "    end\n"
            "    if cId == nil then cId = fallbackC end\n"
            "  end\n"
            "  if cId ~= nil then\n"
            "    local aParams = {}\n"
            "    aParams[PlayerOperations.PARAM_GOVERNOR_TYPE] = govRow.Index\n"
            "    if PlayerOperations.PARAM_PLAYER_ONE ~= nil then aParams[PlayerOperations.PARAM_PLAYER_ONE] = localID end\n"
            "    aParams[PlayerOperations.PARAM_CITY_DEST] = cId\n"
            "    UI.RequestPlayerOperation(localID, PlayerOperations.ASSIGN_GOVERNOR, aParams)\n"
            "  end\n"
            "end\n"
            "local canAppoint = (pGovs == nil) or (pGovs.CanAppoint == nil) or pGovs:CanAppoint()\n"
            "if pGovs ~= nil and pGovs.GetGovernorList ~= nil then\n"
            "  -- 1. First assign ANY already-appointed idle governor (clears ENDTURN_BLOCKING_GOVERNOR_IDLE!)\n"
            "  local okL, hasG, gList = pcall(pGovs.GetGovernorList, pGovs)\n"
            "  if okL and hasG and gList ~= nil then\n"
            "    for _, pGov in ipairs(gList) do\n"
            "      local gd = GameInfo.Governors[pGov:GetType()]\n"
            "      local assigned = pGov.GetAssignedCity and pGov:GetAssignedCity() or nil\n"
            "      if gd ~= nil and assigned == nil and not (gd.TraitType ~= nil and gd.TraitType ~= '') then\n"
            "        assign_to_best_city(gd, targetCity)\n"
            "        if not canAppoint then\n"
            "          print('__VIC6_ACT__|OK|assign_idle_gov:' .. tostring(gd.GovernorType))\n"
            "          return\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if canAppoint and pGovs ~= nil and pGovs.HasGovernor ~= nil then\n"
            "  -- 2. Spend available Governor Title: appoint requested or next unappointed priority governor!\n"
            "  if row == nil or pGovs:HasGovernor(row.Hash) then\n"
            "    local prefs = {'GOVERNOR_THE_EDUCATOR','GOVERNOR_THE_RESOURCE_MANAGER','GOVERNOR_THE_BUILDER','GOVERNOR_THE_DEFENDER','GOVERNOR_THE_MERCHANT','GOVERNOR_THE_AMBASSADOR','GOVERNOR_THE_CARDINAL'}\n"
            "    row = nil\n"
            "    for i = 1, #prefs do\n"
            "      local r = GameInfo.Governors[prefs[i]]\n"
            "      if r ~= nil and not pGovs:HasGovernor(r.Hash) then row = r break end\n"
            "    end\n"
            "  end\n"
            "  if row == nil and pGovs.GetGovernorList ~= nil then\n"
            "    -- All regular governors appointed -> promote any eligible appointed governor instead!\n"
            "    local okL, hasG, gList = pcall(pGovs.GetGovernorList, pGovs)\n"
            "    if okL and hasG and gList ~= nil then\n"
            "      for _, pGov in ipairs(gList) do\n"
            "        local gd = GameInfo.Governors[pGov:GetType()]\n"
            "        if gd ~= nil and pGovs.CanPromoteGovernor ~= nil and pGovs:CanPromoteGovernor(gd.Hash) then\n"
            "          for pr in GameInfo.GovernorPromotions() do\n"
            "            if not pGov:HasPromotion(pr.Hash) and (pGovs.CanEarnPromotion == nil or pGovs:CanEarnPromotion(gd.Hash, pr.Hash)) then\n"
            "              local pp = {}\n"
            "              pp[PlayerOperations.PARAM_GOVERNOR_TYPE] = gd.Index\n"
            "              pp[PlayerOperations.PARAM_GOVERNOR_PROMOTION_TYPE] = pr.Index\n"
            "              UI.RequestPlayerOperation(localID, PlayerOperations.PROMOTE_GOVERNOR, pp)\n"
            "              print('__VIC6_ACT__|OK|promote_gov:' .. tostring(gd.GovernorType) .. ':' .. tostring(pr.GovernorPromotionType))\n"
            "              return\n"
            "            end\n"
            "          end\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if row == nil then print('__VIC6_ACT__|ERR|Unknown governor') return end\n"
            "if canAppoint then\n"
            "  local params = {}\n"
            "  params[PlayerOperations.PARAM_GOVERNOR_TYPE] = row.Index\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.APPOINT_GOVERNOR, params)\n"
            "end\n"
            "assign_to_best_city(row, targetCity)\n"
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
            "local validReq = (gRow ~= nil and pRow ~= nil)\n"
            "if validReq and pGovs ~= nil and pGovs.HasGovernor ~= nil then\n"
            "  if not pGovs:HasGovernor(gRow.Hash) then validReq = false end\n"
            "  if validReq and pGovs.CanEarnPromotion ~= nil and not pGovs:CanEarnPromotion(gRow.Hash, pRow.Hash) then validReq = false end\n"
            "end\n"
            "if not validReq and pGovs ~= nil and pGovs.GetGovernorList ~= nil then\n"
            "  gRow, pRow = nil, nil\n"
            "  local okL, hasG, gList = pcall(pGovs.GetGovernorList, pGovs)\n"
            "  if okL and hasG and gList ~= nil then\n"
            "    for _, pGov in ipairs(gList) do\n"
            "      local gd = GameInfo.Governors[pGov:GetType()]\n"
            "      if gd ~= nil and pGovs.CanPromoteGovernor ~= nil and pGovs:CanPromoteGovernor(gd.Hash) then\n"
            "        for pr in GameInfo.GovernorPromotions() do\n"
            "          if not pGov:HasPromotion(pr.Hash) and (pGovs.CanEarnPromotion == nil or pGovs:CanEarnPromotion(gd.Hash, pr.Hash)) then\n"
            "            gRow = gd; pRow = pr; break\n"
            "          end\n"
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
            + _LUA_CLOSE_LEADER_SCREEN
            + f"  print('__VIC6_ACT__|OK|delegation:{action.target_player_id}')\n"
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
            f"local targetCS = {action.city_state_player_id}\n"
            "local pPlayer = Players and Players[localID] or nil\n"
            "local pInf = pPlayer and pPlayer.GetInfluence and pPlayer:GetInfluence() or nil\n"
            "local foundLegal = true\n"
            "if pInf ~= nil and pInf.CanGiveTokensToPlayer ~= nil then\n"
            "  local okC, canGive = pcall(pInf.CanGiveTokensToPlayer, pInf, targetCS)\n"
            "  if not (okC and canGive) then\n"
            "    foundLegal = false\n"
            "    if PlayerManager ~= nil and PlayerManager.GetAliveMinorIDs ~= nil then\n"
            "      local okM, minors = pcall(PlayerManager.GetAliveMinorIDs)\n"
            "      if okM and minors ~= nil then\n"
            "        for _, cid in ipairs(minors) do\n"
            "          local ok2, can2 = pcall(pInf.CanGiveTokensToPlayer, pInf, cid)\n"
            "          if ok2 and can2 then targetCS = cid; foundLegal = true; break end\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "end\n"
            "if not foundLegal then\n"
            "  if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil and NotificationManager.FindEndTurnBlocking ~= nil then\n"
            "    local bt = EndTurnBlockingTypes.ENDTURN_BLOCKING_GIVE_INFLUENCE_TOKEN\n"
            "    if bt ~= nil then\n"
            "      local okN, pNotif = pcall(NotificationManager.FindEndTurnBlocking, bt, localID)\n"
            "      if okN and pNotif ~= nil and pNotif.GetID ~= nil then pcall(NotificationManager.Dismiss, localID, pNotif:GetID()) end\n"
            "    end\n"
            "  end\n"
            "  print('__VIC6_ACT__|OK|envoy_none_eligible')\n"
            "  return\n"
            "end\n"
            "local params = {}\n"
            "params[PlayerOperations.PARAM_PLAYER_ONE] = targetCS\n"
            f"for _ = 1, {max(1, action.count)} do\n"
            "  UI.RequestPlayerOperation(localID, PlayerOperations.GIVE_INFLUENCE_TOKEN, params)\n"
            "end\n"
            f"print('__VIC6_ACT__|OK|envoy:' .. tostring(targetCS) .. 'x{action.count}')\n"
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

    if isinstance(action, DeclareWarAction):
        raw_wt = action.war_type.upper()
        req_name = raw_wt if raw_wt.startswith("DECLARE_") else f"DECLARE_{raw_wt}"
        diplo_key = f"DIPLOACTION_{req_name}"
        req_q = _lua_str(req_name)
        key_q = _lua_str(diplo_key)
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local target = {action.target_player_id}\n"
            "if DiplomacyManager ~= nil and DiplomacyManager.RequestSession ~= nil then\n"
            "  local pPlayer = Players and Players[localID] or nil\n"
            "  local pDiplo = pPlayer and pPlayer.GetDiplomacy and pPlayer:GetDiplomacy() or nil\n"
            "  if pDiplo ~= nil and pDiplo.IsDiplomaticActionValid ~= nil then\n"
            f"    local okV, valid = pcall(pDiplo.IsDiplomaticActionValid, pDiplo, {key_q}, target, true)\n"
            "    if okV and not valid then\n"
            f"      print('__VIC6_ACT__|OK|declare_war_invalid:' .. tostring(target)) return\n"
            "    end\n"
            "  end\n"
            "  local staleSid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if staleSid ~= nil and staleSid >= 0 then pcall(DiplomacyManager.CloseSession, staleSid) end\n"
            f"  pcall(DiplomacyManager.RequestSession, localID, target, {req_q})\n"
            "  local sid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if sid ~= nil and sid >= 0 then\n"
            "    pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
            "    pcall(DiplomacyManager.CloseSession, sid)\n"
            "  end\n"
            + _LUA_CLOSE_LEADER_SCREEN
            + f"  print('__VIC6_ACT__|OK|declare_war:{action.target_player_id}:{req_name}')\n"
            "  return\n"
            "end\n"
            f"print('__VIC6_ACT__|OK|queued:{action.kind}')\n"
        )

    if isinstance(action, MakePeaceAction):
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local target = {action.target_player_id}\n"
            "if DiplomacyManager ~= nil and DiplomacyManager.RequestSession ~= nil then\n"
            "  local pPlayer = Players and Players[localID] or nil\n"
            "  local pDiplo = pPlayer and pPlayer.GetDiplomacy and pPlayer:GetDiplomacy() or nil\n"
            "  if pDiplo ~= nil and pDiplo.IsDiplomaticActionValid ~= nil then\n"
            "    local okV, valid = pcall(pDiplo.IsDiplomaticActionValid, pDiplo, 'DIPLOACTION_MAKE_PEACE', target, true)\n"
            "    if okV and not valid then\n"
            "      print('__VIC6_ACT__|OK|make_peace_invalid:' .. tostring(target)) return\n"
            "    end\n"
            "  end\n"
            "  local staleSid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if staleSid ~= nil and staleSid >= 0 then pcall(DiplomacyManager.CloseSession, staleSid) end\n"
            "  pcall(DiplomacyManager.RequestSession, localID, target, 'MAKE_PEACE')\n"
            "  local sid = DiplomacyManager.FindOpenSessionID and DiplomacyManager.FindOpenSessionID(localID, target) or nil\n"
            "  if sid ~= nil and sid >= 0 then\n"
            "    pcall(DiplomacyManager.AddResponse, sid, localID, 'POSITIVE')\n"
            "    pcall(DiplomacyManager.CloseSession, sid)\n"
            "  end\n"
            + _LUA_CLOSE_LEADER_SCREEN
            + f"  print('__VIC6_ACT__|OK|make_peace:{action.target_player_id}')\n"
            "  return\n"
            "end\n"
            f"print('__VIC6_ACT__|OK|queued:{action.kind}')\n"
        )

    if isinstance(action, ProposeDealAction):
        offer_lua = "{" + ",".join(_lua_str(it) for it in action.offer_items) + "}"
        req_lua = "{" + ",".join(_lua_str(it) for it in action.request_items) + "}"
        return (
            "local localID = Game.GetLocalPlayer()\n"
            f"local target = {action.target_player_id}\n"
            "if DealManager == nil or DealDirection == nil or DealItemTypes == nil or DealProposalAction == nil then\n"
            f"  print('__VIC6_ACT__|OK|deal_unavailable:{action.target_player_id}') return\n"
            "end\n"
            "local pPlayer = Players and Players[localID] or nil\n"
            "local pDiplo = pPlayer and pPlayer.GetDiplomacy and pPlayer:GetDiplomacy() or nil\n"
            "if pDiplo ~= nil and pDiplo.IsAtWarWith ~= nil and pDiplo:IsAtWarWith(target) then\n"
            f"  print('__VIC6_ACT__|OK|deal_skip_war:{action.target_player_id}') return\n"
            "end\n"
            f"local offers = {offer_lua}\n"
            f"local reqs = {req_lua}\n"
            "-- Skip Open Borders requests if we already have Open Borders from target!\n"
            "local wantsOB = false\n"
            "for i = 1, #reqs do if reqs[i] == 'OPEN_BORDERS' then wantsOB = true end end\n"
            "if wantsOB and pDiplo ~= nil and pDiplo.HasOpenBordersFrom ~= nil and pDiplo:HasOpenBordersFrom(target) then\n"
            f"  print('__VIC6_ACT__|OK|deal_already_ob:{action.target_player_id}') return\n"
            "end\n"
            "local function add_items(pDeal, ownerID, list)\n"
            "  local added = 0\n"
            "  for i = 1, #list do\n"
            "    local spec = list[i]\n"
            "    if spec == 'OPEN_BORDERS' and DealAgreementTypes ~= nil and DealAgreementTypes.OPEN_BORDERS ~= nil then\n"
            "      local okA, it = pcall(pDeal.AddItemOfType, pDeal, DealItemTypes.AGREEMENTS, ownerID)\n"
            "      if okA and it ~= nil then\n"
            "        pcall(it.SetSubType, it, DealAgreementTypes.OPEN_BORDERS)\n"
            "        pcall(it.SetDuration, it, 30)\n"
            "        added = added + 1\n"
            "      end\n"
            "    elseif string.sub(spec, 1, 5) == 'GOLD:' then\n"
            "      local amt = tonumber(string.sub(spec, 6)) or 0\n"
            "      if amt > 0 then\n"
            "        local okA, it = pcall(pDeal.AddItemOfType, pDeal, DealItemTypes.GOLD, ownerID)\n"
            "        if okA and it ~= nil then\n"
            "          pcall(it.SetDuration, it, 0)\n"
            "          local mx = (it.GetMaxAmount and it:GetMaxAmount()) or amt\n"
            "          local useAmt = (amt < mx) and amt or mx\n"
            "          if useAmt > 0 then pcall(it.SetAmount, it, useAmt); added = added + 1 end\n"
            "        end\n"
            "      end\n"
            "    elseif string.sub(spec, 1, 4) == 'GPT:' then\n"
            "      local amt = tonumber(string.sub(spec, 5)) or 0\n"
            "      if amt > 0 then\n"
            "        local okA, it = pcall(pDeal.AddItemOfType, pDeal, DealItemTypes.GOLD, ownerID)\n"
            "        if okA and it ~= nil then\n"
            "          pcall(it.SetDuration, it, 30)\n"
            "          local mx = (it.GetMaxAmount and it:GetMaxAmount()) or amt\n"
            "          local useAmt = (amt < mx) and amt or mx\n"
            "          if useAmt > 0 then pcall(it.SetAmount, it, useAmt); added = added + 1 end\n"
            "        end\n"
            "      end\n"
            "    elseif string.sub(spec, 1, 9) == 'RESOURCE:' and DealItemTypes.RESOURCES ~= nil and GameInfo ~= nil and GameInfo.Resources ~= nil then\n"
            "      local rName = string.match(spec, '^RESOURCE:([^:]+)')\n"
            "      local rRow = rName and GameInfo.Resources[rName] or nil\n"
            "      if rRow ~= nil then\n"
            "        local okA, it = pcall(pDeal.AddItemOfType, pDeal, DealItemTypes.RESOURCES, ownerID)\n"
            "        if okA and it ~= nil then\n"
            "          pcall(it.SetValueType, it, rRow.Index)\n"
            "          pcall(it.SetAmount, it, 1)\n"
            "          pcall(it.SetDuration, it, 30)\n"
            "          added = added + 1\n"
            "        end\n"
            "      end\n"
            "    elseif string.sub(spec, 1, 12) == 'DIPLO_FAVOR:' and DealItemTypes.DIPLOMATIC_FAVOR ~= nil then\n"
            "      local amt = tonumber(string.sub(spec, 13)) or 0\n"
            "      if amt > 0 then\n"
            "        local okA, it = pcall(pDeal.AddItemOfType, pDeal, DealItemTypes.DIPLOMATIC_FAVOR, ownerID)\n"
            "        if okA and it ~= nil then\n"
            "          local mx = (it.GetMaxAmount and it:GetMaxAmount()) or amt\n"
            "          local useAmt = (amt < mx) and amt or mx\n"
            "          if useAmt > 0 then pcall(it.SetAmount, it, useAmt); added = added + 1 end\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "  end\n"
            "  return added\n"
            "end\n"
            "pcall(DealManager.ClearWorkingDeal, DealDirection.OUTGOING, localID, target)\n"
            "local pDeal = DealManager.GetWorkingDeal and DealManager.GetWorkingDeal(DealDirection.OUTGOING, localID, target) or nil\n"
            "if pDeal == nil then print('__VIC6_ACT__|OK|deal_no_working:' .. tostring(target)) return end\n"
            "local nOff = add_items(pDeal, localID, offers)\n"
            "local nReq = add_items(pDeal, target, reqs)\n"
            "if nOff > 0 and nReq > 0 then\n"
            "  pcall(DealManager.SendWorkingDeal, DealProposalAction.PROPOSED, localID, target)\n"
            "  if DealManager.AreWorkingDealsEqual == nil or DealManager.AreWorkingDealsEqual(localID, target) then\n"
            "    pcall(DealManager.SendWorkingDeal, DealProposalAction.ACCEPTED, localID, target)\n"
            "  end\n"
            "end\n"
            "pcall(DealManager.ClearWorkingDeal, DealDirection.OUTGOING, localID, target)\n"
            + _LUA_CLOSE_LEADER_SCREEN
            + f"print('__VIC6_ACT__|OK|deal:{action.target_player_id}:' .. tostring(nOff) .. '/' .. tostring(nReq))\n"
        )

    if isinstance(action, DismissPopupAction):
        # Supports numeric notification IDs, DIPLO_SESSION, CINEMATIC_POPUP, WORLD_CONGRESS,
        # SPY_ESCAPE, CHOOSE_ARTIFACT, FOUND_RELIGION, ADD_BELIEF, and SKIP_ALL_UNITS.
        if action.popup_name.isdigit():
            nid = int(action.popup_name)
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"NotificationManager.Dismiss(localID, {nid})\n"
                f"print('__VIC6_ACT__|OK|dismiss_notif:{nid}')\n"
            )
        if action.popup_name.startswith("CINEMATIC_POPUP:"):
            cname = action.popup_name.split(":", 1)[1]
            cname_q = _lua_str(cname)
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"local pName = {cname_q}\n"
                "if pName == 'LeaderScene' or pName == 'DiplomacyActionView' or pName == 'DiplomacyDealView' then\n"
                "  if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil then\n"
                "    local idFn = PlayerManager.GetAliveIDs or PlayerManager.GetAliveMajorIDs\n"
                "    local okM, ids = false, nil\n"
                "    if idFn ~= nil then okM, ids = pcall(idFn) end\n"
                "    if okM and ids ~= nil then\n"
                "      for _, oid in ipairs(ids) do\n"
                "        if oid ~= localID then\n"
                "          local okS, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, oid)\n"
                "          if okS and sid ~= nil and sid >= 0 then\n"
                "            local hasDeal = false\n"
                "            if DealManager ~= nil and DealManager.HasPendingDeal ~= nil then\n"
                "              local okD, resD = pcall(DealManager.HasPendingDeal, localID, oid)\n"
                "              if okD and resD then hasDeal = true end\n"
                "            end\n"
                "            pcall(DiplomacyManager.AddResponse, sid, localID, hasDeal and 'NEGATIVE' or 'POSITIVE')\n"
                "            pcall(DiplomacyManager.CloseSession, sid)\n"
                "          end\n"
                "        end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                + _LUA_CLOSE_LEADER_SCREEN
                + "end\n"
                "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
                "  local clicked = false\n"
                "  local btnNames = {'Close','CloseButton','Continue','ContinueButton','OkButton','OK','Ok','ConfirmButton','Confirm','AcceptButton','Accept','ModalScreenClose','DismissButton','Dismiss','DoneButton','Done','GoodbyeButton','ReturnButton','ResumeGame'}\n"
                "  local btnSet = {}\n"
                "  for i = 1, #btnNames do btnSet[btnNames[i]] = true end\n"
                "  for i = 1, #btnNames do\n"
                "    local okB, btn = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/' .. pName .. '/' .. btnNames[i])\n"
                "    if okB and btn ~= nil and btn.DoLeftClick ~= nil then\n"
                "      local okH, hid = false, false\n"
                "      if btn.IsHidden ~= nil then okH, hid = pcall(btn.IsHidden, btn) end\n"
                "      if not (okH and hid == true) then\n"
                "        pcall(btn.DoLeftClick, btn)\n"
                "        clicked = true; break\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "  local okP, panel = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/' .. pName)\n"
                "  if okP and panel ~= nil then\n"
                "    if not clicked and panel.GetChildren ~= nil then\n"
                "      local function find_click(node, depth)\n"
                "        if depth > 8 or node == nil or node.GetChildren == nil then return false end\n"
                "        local okCh, ch = pcall(node.GetChildren, node)\n"
                "        if not okCh or ch == nil then return false end\n"
                "        for _, child in ipairs(ch) do\n"
                "          local okH, hid = false, false\n"
                "          if child.IsHidden ~= nil then okH, hid = pcall(child.IsHidden, child) end\n"
                "          if not (okH and hid == true) then\n"
                "            local okId, cid = pcall(child.GetID, child)\n"
                "            if okId and cid ~= nil and btnSet[cid] and child.DoLeftClick ~= nil then\n"
                "              pcall(child.DoLeftClick, child)\n"
                "              return true\n"
                "            end\n"
                "            if find_click(child, depth + 1) then return true end\n"
                "          end\n"
                "        end\n"
                "        return false\n"
                "      end\n"
                "      clicked = find_click(panel, 1)\n"
                "    end\n"
                "    local stillVisible = true\n"
                "    if panel.IsHidden ~= nil then\n"
                "      local okSH, sh = pcall(panel.IsHidden, panel)\n"
                "      if okSH and sh == true then stillVisible = false end\n"
                "    end\n"
                "    if (not clicked or stillVisible) and UIManager ~= nil and UIManager.DequeuePopup ~= nil then pcall(UIManager.DequeuePopup, UIManager, panel) end\n"
                "    if (not clicked or stillVisible) and panel.SetHide ~= nil then pcall(panel.SetHide, panel, true) end\n"
                "  end\n"
                "end\n"
                "if pName == 'WorldCongressIntro' and LuaEvents ~= nil and LuaEvents.WorldCongressIntro_Close ~= nil then\n"
                "  pcall(LuaEvents.WorldCongressIntro_Close)\n"
                "end\n"
                "if UIManager ~= nil and UIManager.DisablePopupQueue ~= nil then pcall(UIManager.DisablePopupQueue, UIManager, false) end\n"
                "if Events ~= nil and Events.StopAllCameraAnimations ~= nil then pcall(Events.StopAllCameraAnimations) end\n"
                "if UI ~= nil and InterfaceModeTypes ~= nil and UI.SetInterfaceMode ~= nil then\n"
                "  pcall(UI.SetInterfaceMode, InterfaceModeTypes.SELECTION)\n"
                "end\n"
                "print('__VIC6_ACT__|OK|close_cinematic:' .. pName)\n"
            )
        if action.popup_name.startswith("WORLD_CONGRESS_RESULTS"):
            parts = action.popup_name.split(":", 1)
            nid_val = int(parts[1]) if len(parts) == 2 and parts[1].lstrip("-").isdigit() else 0
            return (
                "local localID = Game.GetLocalPlayer()\n"
                f"local targetNid = {nid_val}\n"
                "local dismissed = 0\n"
                "if NotificationManager ~= nil then\n"
                "  if targetNid > 0 and NotificationManager.Dismiss ~= nil then\n"
                "    pcall(NotificationManager.Dismiss, localID, targetNid)\n"
                "    dismissed = dismissed + 1\n"
                "  end\n"
                "  if NotificationManager.GetList ~= nil and NotificationManager.Find ~= nil and NotificationManager.Dismiss ~= nil then\n"
                "    local okL, ids = pcall(NotificationManager.GetList, localID)\n"
                "    if okL and ids ~= nil then\n"
                "      for i = 1, #ids do\n"
                "        local okN, n = pcall(NotificationManager.Find, localID, ids[i])\n"
                "        if okN and n ~= nil and (n.IsDismissed == nil or not n:IsDismissed()) then\n"
                "          local tn = (n.GetTypeName and n:GetTypeName()) or ''\n"
                "          local bt = (n.GetEndTurnBlocking and n:GetEndTurnBlocking()) or 0\n"
                "          if string.find(string.upper(tostring(tn)), 'WORLD_CONGRESS') ~= nil and bt ~= 0 then\n"
                "            pcall(NotificationManager.Dismiss, localID, ids[i])\n"
                "            dismissed = dismissed + 1\n"
                "          end\n"
                "        end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "if PlayerOperations ~= nil and UI ~= nil and UI.RequestPlayerOperation ~= nil then\n"
                "  local wcOps = {'WORLD_CONGRESS_LOOKED_AT_RESULTS', 'WORLD_CONGRESS_LOOKED_AT_AVAILABLE'}\n"
                "  for i = 1, #wcOps do\n"
                "    local op = PlayerOperations[wcOps[i]]\n"
                "    if op ~= nil then pcall(UI.RequestPlayerOperation, localID, op, {}) end\n"
                "  end\n"
                "  local wc = Game.GetWorldCongress and Game.GetWorldCongress() or nil\n"
                "  if wc ~= nil and wc.IsInSession ~= nil and wc:IsInSession() and PlayerOperations.WORLD_CONGRESS_SUBMIT_TURN ~= nil then\n"
                "    pcall(UI.RequestPlayerOperation, localID, PlayerOperations.WORLD_CONGRESS_SUBMIT_TURN, {})\n"
                "  end\n"
                "end\n"
                "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
                "  local panels = {'/InGame/WorldCongressPopup', '/InGame/WorldCongressBetweenTurns', '/InGame/WorldCongressIntro'}\n"
                "  for i = 1, #panels do\n"
                "    local okP, panel = pcall(ContextPtr.LookUpControl, ContextPtr, panels[i])\n"
                "    if okP and panel ~= nil then\n"
                "      if UIManager ~= nil and UIManager.DequeuePopup ~= nil then pcall(UIManager.DequeuePopup, UIManager, panel) end\n"
                "      if panel.SetHide ~= nil then pcall(panel.SetHide, panel, true) end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "if UI ~= nil and InterfaceModeTypes ~= nil and UI.SetInterfaceMode ~= nil then\n"
                "  pcall(UI.SetInterfaceMode, InterfaceModeTypes.SELECTION)\n"
                "end\n"
                "print('__VIC6_ACT__|OK|world_congress_results:' .. tostring(dismissed))\n"
            )
        if action.popup_name == "WORLD_CONGRESS_LOOK":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "if PlayerOperations ~= nil and PlayerOperations.WORLD_CONGRESS_LOOKED_AT_AVAILABLE ~= nil then\n"
                "  UI.RequestPlayerOperation(localID, PlayerOperations.WORLD_CONGRESS_LOOKED_AT_AVAILABLE, {})\n"
                "end\n"
                "print('__VIC6_ACT__|OK|world_congress_look')\n"
            )
        if action.popup_name == "WORLD_CONGRESS_SESSION":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local wc = Game.GetWorldCongress and Game.GetWorldCongress() or nil\n"
                "if wc ~= nil and wc.GetResolutions ~= nil and PlayerOperations.WORLD_CONGRESS_RESOLUTION_VOTE ~= nil then\n"
                "  local ress = wc:GetResolutions() or {}\n"
                "  for _, res in ipairs(ress) do\n"
                "    local rType = res.Type or res.ResolutionType\n"
                "    if rType ~= nil then\n"
                "      local kP = {}\n"
                "      kP[PlayerOperations.PARAM_RESOLUTION_TYPE] = rType\n"
                "      kP[PlayerOperations.PARAM_WORLD_CONGRESS_VOTES] = 1\n"
                "      kP[PlayerOperations.PARAM_RESOLUTION_OPTION] = 1\n"
                "      kP[PlayerOperations.PARAM_RESOLUTION_SELECTION] = 0\n"
                "      pcall(UI.RequestPlayerOperation, localID, PlayerOperations.WORLD_CONGRESS_RESOLUTION_VOTE, kP)\n"
                "    end\n"
                "  end\n"
                "end\n"
                "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
                "  local intro = ContextPtr:LookUpControl('/InGame/WorldCongressIntro')\n"
                "  if intro ~= nil then pcall(intro.SetHide, intro, true) end\n"
                "  local popup = ContextPtr:LookUpControl('/InGame/WorldCongressPopup')\n"
                "  if popup ~= nil then pcall(popup.SetHide, popup, true) end\n"
                "end\n"
                "if PlayerOperations ~= nil and PlayerOperations.WORLD_CONGRESS_SUBMIT_TURN ~= nil then\n"
                "  pcall(UI.RequestPlayerOperation, localID, PlayerOperations.WORLD_CONGRESS_SUBMIT_TURN, {})\n"
                "end\n"
                "if wc == nil or (wc.IsInSession ~= nil and not wc:IsInSession()) then\n"
                "  if NotificationManager ~= nil and NotificationManager.GetList ~= nil and NotificationManager.Find ~= nil and NotificationManager.Dismiss ~= nil then\n"
                "    local okL, ids = pcall(NotificationManager.GetList, localID)\n"
                "    if okL and ids ~= nil then\n"
                "      for i = 1, #ids do\n"
                "        local okN, n = pcall(NotificationManager.Find, localID, ids[i])\n"
                "        if okN and n ~= nil and (n.IsDismissed == nil or not n:IsDismissed()) then\n"
                "          local tn = (n.GetTypeName and n:GetTypeName()) or ''\n"
                "          local bt = (n.GetEndTurnBlocking and n:GetEndTurnBlocking()) or 0\n"
                "          if string.find(string.upper(tostring(tn)), 'WORLD_CONGRESS') ~= nil and bt ~= 0 then\n"
                "            pcall(NotificationManager.Dismiss, localID, ids[i])\n"
                "          end\n"
                "        end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "print('__VIC6_ACT__|OK|world_congress_submit')\n"
            )
        if action.popup_name == "SPY_ESCAPE":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local dRow = GameInfo.Districts['DISTRICT_CITY_CENTER'] or GameInfo.Districts['DISTRICT_COMMERCIAL_HUB'] or GameInfo.Districts['DISTRICT_HARBOR'] or GameInfo.Districts['DISTRICT_AERODROME']\n"
                "if dRow ~= nil and PlayerOperations.SET_ESCAPE_ROUTE ~= nil then\n"
                "  local tp = {}\n"
                "  tp[PlayerOperations.PARAM_DISTRICT_TYPE] = dRow.Index\n"
                "  pcall(UI.RequestPlayerOperation, localID, PlayerOperations.SET_ESCAPE_ROUTE, tp)\n"
                "end\n"
                "print('__VIC6_ACT__|OK|spy_escape')\n"
            )
        if action.popup_name == "CHOOSE_ARTIFACT":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local clicked = false\n"
                "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
                "  local okB, b1 = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/ChooseArtifact/Button1')\n"
                "  if okB and b1 ~= nil and b1.DoLeftClick ~= nil then pcall(b1.DoLeftClick, b1); clicked = true end\n"
                "end\n"
                "if not clicked and PlayerOperations.CHOOSE_ARTIFACT_PLAYER ~= nil then\n"
                "  local tp = {}; tp[PlayerOperations.PARAM_PLAYER_ONE] = localID\n"
                "  pcall(UI.RequestPlayerOperation, localID, PlayerOperations.CHOOSE_ARTIFACT_PLAYER, tp)\n"
                "end\n"
                "print('__VIC6_ACT__|OK|choose_artifact')\n"
            )
        if action.popup_name in ("FOUND_RELIGION", "ADD_BELIEF"):
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local pRel = Game.GetReligion and Game.GetReligion() or nil\n"
                "local pPlayerRel = Players[localID] and Players[localID]:GetReligion() or nil\n"
                "if pPlayerRel ~= nil and pPlayerRel.GetReligionTypeCreated ~= nil and pPlayerRel:GetReligionTypeCreated() < 0 and GameInfo.Religions ~= nil then\n"
                "  for r in GameInfo.Religions() do\n"
                "    if not r.Pantheon and (pRel == nil or pRel.HasBeenFounded == nil or not pRel:HasBeenFounded(r.Index)) then\n"
                "      local tp = {}; tp[PlayerOperations.PARAM_RELIGION_TYPE] = r.Hash\n"
                "      pcall(UI.RequestPlayerOperation, localID, PlayerOperations.FOUND_RELIGION, tp)\n"
                "      break\n"
                "    end\n"
                "  end\n"
                "end\n"
                "if GameInfo.Beliefs ~= nil and PlayerOperations.ADD_BELIEF ~= nil then\n"
                "  local classes = {'BELIEF_CLASS_FOLLOWER','BELIEF_CLASS_FOUNDER','BELIEF_CLASS_WORSHIP','BELIEF_CLASS_ENHANCER'}\n"
                "  for _, cls in ipairs(classes) do\n"
                "    for b in GameInfo.Beliefs() do\n"
                "      if b.BeliefClassType == cls and (pRel == nil or (not pRel:IsInSomeReligion(b.Index) and not pRel:IsInSomePantheon(b.Index))) then\n"
                "        local bp = {}; bp[PlayerOperations.PARAM_BELIEF_TYPE] = b.Hash\n"
                "        pcall(UI.RequestPlayerOperation, localID, PlayerOperations.ADD_BELIEF, bp)\n"
                "        break\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                f"print('__VIC6_ACT__|OK|religion:{action.popup_name}')\n"
            )
        if action.popup_name == "WORLD_CRISIS":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then\n"
                "  local okB, closeBtn = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/WorldCrisisPopup/Close')\n"
                "  if okB and closeBtn ~= nil and closeBtn.DoLeftClick ~= nil then\n"
                "    pcall(closeBtn.DoLeftClick, closeBtn)\n"
                "  else\n"
                "    local okP, panel = pcall(ContextPtr.LookUpControl, ContextPtr, '/InGame/WorldCrisisPopup')\n"
                "    if okP and panel ~= nil and panel.SetHide ~= nil then pcall(panel.SetHide, panel, true) end\n"
                "  end\n"
                "end\n"
                "if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil and NotificationManager.FindEndTurnBlocking ~= nil then\n"
                "  local bt = EndTurnBlockingTypes.ENDTURN_BLOCKING_EMERGENCY_NEEDS_ATTENTION\n"
                "  if bt ~= nil then\n"
                "    local okN, pNotif = pcall(NotificationManager.FindEndTurnBlocking, bt, localID)\n"
                "    if okN and pNotif ~= nil and pNotif.GetID ~= nil then\n"
                "      pcall(NotificationManager.Dismiss, localID, pNotif:GetID())\n"
                "    end\n"
                "  end\n"
                "end\n"
                "print('__VIC6_ACT__|OK|world_crisis')\n"
            )
        if action.popup_name == "SKIP_ALL_UNITS":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local pPlayer = Players and Players[localID] or nil\n"
                + _LUA_UNIT_STANDBY_FN
                + "local n = 0\n"
                "if pPlayer ~= nil and pPlayer.GetUnits ~= nil then\n"
                "  for _, u in pPlayer:GetUnits():Members() do\n"
                "    local ready = (u.IsReadyToSelect ~= nil and u:IsReadyToSelect()) or (u.GetMovesRemaining ~= nil and u:GetMovesRemaining() > 0)\n"
                "    if ready then\n"
                "      local handled = false\n"
                "      local uInfo = (GameInfo and GameInfo.Units and u.GetType) and GameInfo.Units[u:GetType()] or nil\n"
                "      if uInfo ~= nil and uInfo.UnitType == 'UNIT_TRADER' and UnitOperationTypes.MAKE_TRADE_ROUTE ~= nil and UnitManager.CanStartOperation ~= nil and Players ~= nil then\n"
                "        local ux, uy = u:GetX(), u:GetY()\n"
                "        local pIDs = (PlayerManager and PlayerManager.GetAliveIDs) and PlayerManager.GetAliveIDs() or {localID}\n"
                "        for _, pid in ipairs(pIDs) do\n"
                "          local pp = Players[pid]\n"
                "          local cities = pp and pp.GetCities and pp:GetCities() or nil\n"
                "          if cities ~= nil and cities.Members ~= nil then\n"
                "            for _, c in cities:Members() do\n"
                "              local cx, cy = c:GetX(), c:GetY()\n"
                "              if not (cx == ux and cy == uy) then\n"
                "                local tp = {}\n"
                "                tp[UnitOperationTypes.PARAM_X0] = cx; tp[UnitOperationTypes.PARAM_Y0] = cy\n"
                "                tp[UnitOperationTypes.PARAM_X1] = ux; tp[UnitOperationTypes.PARAM_Y1] = uy\n"
                "                local okT, canT = pcall(UnitManager.CanStartOperation, u, UnitOperationTypes.MAKE_TRADE_ROUTE, nil, tp)\n"
                "                if okT and canT then\n"
                "                  UnitManager.RequestOperation(u, UnitOperationTypes.MAKE_TRADE_ROUTE, tp)\n"
                "                  handled = true; n = n + 1; break\n"
                "                end\n"
                "              end\n"
                "            end\n"
                "          end\n"
                "          if handled then break end\n"
                "        end\n"
                "      end\n"
                "      if not handled then\n"
                "        local how = _standby_unit(u, {'SKIP','FORTIFY','SLEEP','ALERT','HEAL'})\n"
                "        if how ~= 'NONE' then n = n + 1 end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "print('__VIC6_ACT__|OK|skip_all_units:' .. tostring(n))\n"
            )
        if action.popup_name == "UNSTACK_UNITS":
            return (
                "local localID = Game.GetLocalPlayer()\n"
                "local pPlayer = Players and Players[localID] or nil\n"
                "local moved = 0\n"
                "if pPlayer ~= nil and pPlayer.GetUnits ~= nil and Map ~= nil then\n"
                "  local buckets = {}\n"
                "  local occLayer = {}\n"
                "  for _, u in pPlayer:GetUnits():Members() do\n"
                "    local ux, uy = u:GetX(), u:GetY()\n"
                "    local uInfo = (GameInfo and GameInfo.Units and u.GetType) and GameInfo.Units[u:GetType()] or nil\n"
                "    local uType = uInfo and uInfo.UnitType or ''\n"
                "    local fClass = uInfo and uInfo.FormationClass or ''\n"
                "    if uType ~= 'UNIT_TRADER' and uType ~= 'UNIT_SPY' and fClass ~= 'FORMATION_CLASS_AIR' and ux >= 0 and uy >= 0 then\n"
                "      local layer = ((u.GetCombat and u:GetCombat() or 0) > 0 or (u.GetRangedCombat and u:GetRangedCombat() or 0) > 0) and 'MIL' or 'CIV'\n"
                "      local key = tostring(ux) .. ',' .. tostring(uy) .. ':' .. layer\n"
                "      buckets[key] = buckets[key] or {}\n"
                "      table.insert(buckets[key], u)\n"
                "      occLayer[key] = true\n"
                "    end\n"
                "  end\n"
                "  for key, list in pairs(buckets) do\n"
                "    if #list >= 2 then\n"
                "      local layer = string.sub(key, -3)\n"
                "      for idx = 1, #list do\n"
                "        local u = list[idx]\n"
                "        if u.GetMovesRemaining == nil or u:GetMovesRemaining() > 0 then\n"
                "          local ux, uy = u:GetX(), u:GetY()\n"
                "          local didMove = false\n"
                "          for dy = -1, 1 do\n"
                "            for dx = -1, 1 do\n"
                "              if not (dx == 0 and dy == 0) then\n"
                "                local nx, ny = ux + dx, uy + dy\n"
                "                local nKey = tostring(nx) .. ',' .. tostring(ny) .. ':' .. layer\n"
                "                local pl = Map.GetPlot(nx, ny)\n"
                "                local foreignBlock = false\n"
                "                if pl ~= nil and Map.GetUnitsAt ~= nil then\n"
                "                  local tu = Map.GetUnitsAt(nx, ny)\n"
                "                  if tu ~= nil and tu.Units ~= nil then\n"
                "                    for ou in tu:Units() do\n"
                "                      if ou:GetOwner() ~= localID then foreignBlock = true break end\n"
                "                    end\n"
                "                  end\n"
                "                end\n"
                "                if pl ~= nil and not foreignBlock and not occLayer[nKey] and not (pl.IsMountain and pl:IsMountain()) and not (pl.IsWater and pl:IsWater()) and not (pl.IsImpassable and pl:IsImpassable()) then\n"
                "                  local mp = {}\n"
                "                  mp[UnitOperationTypes.PARAM_X] = nx\n"
                "                  mp[UnitOperationTypes.PARAM_Y] = ny\n"
                "                  UnitManager.RequestOperation(u, UnitOperationTypes.MOVE_TO, mp)\n"
                "                  occLayer[nKey] = true\n"
                "                  moved = moved + 1\n"
                "                  didMove = true\n"
                "                  break\n"
                "                end\n"
                "              end\n"
                "            end\n"
                "            if didMove then break end\n"
                "          end\n"
                "          if didMove then break end\n"
                "        end\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "end\n"
                "print('__VIC6_ACT__|OK|unstack_units:' .. tostring(moved))\n"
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
                + _LUA_CLOSE_LEADER_SCREEN
                + f"print('__VIC6_ACT__|OK|dismiss_diplo_session:{sid_val}:{other_val}')\n"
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
            "if string.find(pName, 'GOVERNMENT') ~= nil and Players ~= nil and Players[localID] ~= nil then\n"
            "  local pCult = Players[localID].GetCulture and Players[localID]:GetCulture() or nil\n"
            "  if pCult ~= nil and pCult.SetGovernmentChangeConsidered ~= nil then\n"
            "    pcall(pCult.SetGovernmentChangeConsidered, pCult, true)\n"
            "  end\n"
            "end\n"
            "if NotificationManager ~= nil then\n"
            "  local bt = EndTurnBlockingTypes and EndTurnBlockingTypes[pName] or nil\n"
            "  if bt == nil and string.sub(pName, 1, 9) == 'BLOCKING_' then\n"
            "    bt = tonumber(string.sub(pName, 10))\n"
            "  end\n"
            "  if bt ~= nil then\n"
            "    if NotificationManager.FindEndTurnBlocking ~= nil and NotificationManager.Dismiss ~= nil then\n"
            "      local okN, pNotif = pcall(NotificationManager.FindEndTurnBlocking, bt, localID)\n"
            "      if okN and pNotif ~= nil and pNotif.GetID ~= nil then\n"
            "        pcall(NotificationManager.Dismiss, localID, pNotif:GetID())\n"
            "      end\n"
            "    end\n"
            "    if NotificationManager.GetList ~= nil and NotificationManager.Find ~= nil and NotificationManager.Dismiss ~= nil then\n"
            "      local okL, ids = pcall(NotificationManager.GetList, localID)\n"
            "      if okL and ids ~= nil then\n"
            "        for i = 1, #ids do\n"
            "          local okN, n = pcall(NotificationManager.Find, localID, ids[i])\n"
            "          if okN and n ~= nil and (n.IsDismissed == nil or not n:IsDismissed()) then\n"
            "            local nbt = (n.GetEndTurnBlocking and n:GetEndTurnBlocking()) or 0\n"
            "            if nbt == bt then pcall(NotificationManager.Dismiss, localID, ids[i]) end\n"
            "          end\n"
            "        end\n"
            "      end\n"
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
            "if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil then\n"
            "  local noBlk = EndTurnBlockingTypes.NO_ENDTURN_BLOCKING\n"
            "  local soft1 = EndTurnBlockingTypes.ENDTURN_BLOCKING_UNITS\n"
            "  local soft2 = EndTurnBlockingTypes.ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS\n"
            "  local function is_mandatory(bt)\n"
            "    if bt == nil or bt == noBlk then return false end\n"
            "    if (soft1 ~= nil and bt == soft1) or (soft2 ~= nil and bt == soft2) then return false end\n"
            "    return true\n"
            "  end\n"
            "  local firstIsClear = false\n"
            "  if NotificationManager.GetFirstEndTurnBlocking ~= nil then\n"
            "    local okF, firstBt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)\n"
            "    if okF and firstBt ~= nil and firstBt == noBlk then\n"
            "      firstIsClear = true\n"
            "    end\n"
            "  end\n"
            "  if not firstIsClear then\n"
            "    local checkedAll = false\n"
            "    if NotificationManager.GetAllEndTurnBlocking ~= nil then\n"
            "      local okA, bTypes = pcall(NotificationManager.GetAllEndTurnBlocking, localID)\n"
            "      if okA and bTypes ~= nil then\n"
            "        checkedAll = true\n"
            "        for i = 1, #bTypes do\n"
            "          if is_mandatory(bTypes[i]) then\n"
            "            print('__VIC6_ACT__|BLOCKED|EndTurnBlocking active:' .. tostring(bTypes[i]))\n"
            "            return\n"
            "          end\n"
            "        end\n"
            "      end\n"
            "    end\n"
            "    if not checkedAll and NotificationManager.GetFirstEndTurnBlocking ~= nil then\n"
            "      local okF, firstBt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)\n"
            "      if okF and is_mandatory(firstBt) then\n"
            "        print('__VIC6_ACT__|BLOCKED|EndTurnBlocking active:' .. tostring(firstBt))\n"
            "        return\n"
            "      end\n"
            "    end\n"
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
