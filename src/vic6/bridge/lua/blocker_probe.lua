-- vic6 InGame Lua 5.1 Blocker & End-Turn Readiness Probe
-- Reports UI.CanEndTurn() and every active blocking notification / pending prompt.

local function safe_str(val)
    if val == nil then return "" end
    local s = tostring(val)
    s = string.gsub(s, "|", "/")
    s = string.gsub(s, "\n", " ")
    s = string.gsub(s, "\r", " ")
    return s
end

local function safe_call(obj, methodName, defaultVal, ...)
    if obj == nil then return defaultVal end
    local fn = obj[methodName]
    if fn == nil then return defaultVal end
    local ok, res = pcall(fn, obj, ...)
    if not ok or res == nil then return defaultVal end
    return res
end

local function safe_call_any(obj, names, defaultVal, ...)
    if obj == nil then return defaultVal end
    for i = 1, #names do
        local fn = obj[names[i]]
        if fn ~= nil then
            local ok, res = pcall(fn, obj, ...)
            if ok and res ~= nil then
                return res
            end
        end
    end
    return defaultVal
end

local localID = Game.GetLocalPlayer()
local pPlayer = Players[localID]

-- 0. Turn readiness (matches ActionPanel.lua line 136: IsTurnActiveComplete & not UI.IsProcessingMessages)
local turnReady = 1
if pPlayer ~= nil and pPlayer.IsTurnActiveComplete ~= nil then
    if not safe_call(pPlayer, "IsTurnActiveComplete", true) then
        turnReady = 0
    end
end
if UI ~= nil and UI.IsProcessingMessages ~= nil then
    local okProc, isProc = pcall(UI.IsProcessingMessages)
    if okProc and isProc then
        turnReady = 0
    end
end

local uiCanEnd = 0
if UI ~= nil and UI.CanEndTurn ~= nil then
    local ok, res = pcall(UI.CanEndTurn)
    if ok and res then uiCanEnd = 1 end
end

local outLines = {}
local hasHardBlocker = false
local seenState = {}
local function add_state_blocker(btype, entityId, msg, isHard)
    local key = tostring(btype) .. ":" .. tostring(entityId)
    if seenState[key] then return end
    seenState[key] = true
    table.insert(outLines, "STATE_BLOCKER|" .. safe_str(btype) .. "|" .. tostring(entityId) .. "|" .. safe_str(msg))
    if isHard then hasHardBlocker = true end
end

-- 1. Active end-turn blocking notifications
if NotificationManager ~= nil and NotificationManager.GetList ~= nil then
    local okList, notifIDs = pcall(NotificationManager.GetList, localID)
    if okList and notifIDs ~= nil then
        for i = 1, #notifIDs do
            local nid = notifIDs[i]
            local okFind, pNotif = pcall(NotificationManager.Find, localID, nid)
            if okFind and pNotif ~= nil and not safe_call(pNotif, "IsDismissed", false) then
                local nTypeName = safe_call(pNotif, "GetTypeName", "")
                local msg = safe_call(pNotif, "GetMessage", "")
                local isBlocking = 0
                if pNotif.GetEndTurnBlocking ~= nil then
                    local btVal = safe_call(pNotif, "GetEndTurnBlocking", 0)
                    if btVal ~= nil and btVal ~= 0 then isBlocking = 1 end
                elseif safe_call(pNotif, "IsEndTurnBlocking", false) then
                    isBlocking = 1
                end
                table.insert(
                    outLines,
                    "NOTIF|"
                    .. tostring(nid) .. "|"
                    .. safe_str(nTypeName) .. "|"
                    .. tostring(isBlocking) .. "|"
                    .. safe_str(msg)
                )
            end
        end
    end
end

-- 1B. Official Firaxis EndTurnBlockingTypes scan (GetFirstEndTurnBlocking + GetAllEndTurnBlocking)
-- NOTE: In real Civ 6, UI.CanEndTurn() often returns true even while EndTurnBlockingTypes are active!
-- ActionPanel.lua checks GetFirstEndTurnBlocking(localID) == NO_ENDTURN_BLOCKING first.
-- Conversely, Firaxis's own C++ engine computes the exact legal set of all 26 end-turn blockers
-- (never false-positiving on Turn 1 empty Chiefdom slots, 0-city starts, or post-submit World Congress).
local hasOfficialBlockingAPI = (
    NotificationManager ~= nil
    and NotificationManager.GetAllEndTurnBlocking ~= nil
    and EndTurnBlockingTypes ~= nil
)
local officialActive = {}
if hasOfficialBlockingAPI then
    local rev = {}
    for k, v in pairs(EndTurnBlockingTypes) do
        if type(v) == "number" then rev[v] = k end
    end
    local noBlock = EndTurnBlockingTypes.NO_ENDTURN_BLOCKING
    local firstIsClear = false
    if NotificationManager.GetFirstEndTurnBlocking ~= nil then
        local okFirst, firstBt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)
        if okFirst and firstBt ~= nil then
            if firstBt == noBlock then
                firstIsClear = true
            else
                local bName = rev[firstBt] or ("BLOCKING_" .. tostring(firstBt))
                officialActive[bName] = true
                add_state_blocker(bName, 0, "FirstEndTurnBlocking", true)
            end
        end
    end
    if not firstIsClear then
        local okAll, bTypes = pcall(NotificationManager.GetAllEndTurnBlocking, localID)
        if okAll and bTypes ~= nil then
            for i = 1, #bTypes do
                local bt = bTypes[i]
                if bt ~= nil and bt ~= noBlock then
                    local bName = rev[bt] or ("BLOCKING_" .. tostring(bt))
                    officialActive[bName] = true
                    add_state_blocker(bName, 0, "EndTurnBlocking", true)
                end
            end
        end
    end
end

-- 1C. Engine holds NOT tracked in EndTurnBlockingTypes: Open AI Diplomacy sessions
if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil then
    local idFn = PlayerManager.GetAliveIDs or PlayerManager.GetAliveMajorIDs
    if idFn ~= nil then
        local okMaj, allIDs = pcall(idFn)
        if okMaj and allIDs ~= nil then
            for i = 1, #allIDs do
                local otherID = allIDs[i]
                if otherID ~= localID then
                    local okSid, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, otherID)
                    if okSid and sid ~= nil and sid >= 0 then
                        add_state_blocker("DIPLOMACY_SESSION", sid, tostring(otherID), true)
                    end
                end
            end
        end
    end
end

-- 1D. Engine holds NOT tracked in EndTurnBlockingTypes: Locking Cinematic / Modal / Diplo Popups
if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then
    local lockPopups = {
        "WonderBuiltPopup",
        "NaturalWonderPopup",
        "NaturalDisasterPopup",
        "ProjectBuiltPopup",
        "RockBandMoviePopup",
        "RockBandPopup",
        "SecretSocietyPopup",
        "CreateCorporationPopup",
        "EraCompletePopup",
        "EraReviewPopup",
        "HistoricMoments",
        "ExpansionIntro",
        "TechCivicCompletedPopup",
        "BoostUnlockedPopup",
        "AdvisorPopup",
        "InGamePopup",
        "EventPopup",
        "UnitCaptured",
        "EspionagePopup",
        "DeclareWarPopup",
        "LeaderScene",
        "DiplomacyActionView",
        "DiplomacyDealView",
        "WorldCrisisPopup",
        "WorldCongressIntro",
        "WorldCongressBetweenTurns",
        "PausePanel",
        "NewTurnPanel",
        "PlayerChange",
        "PBCNotificationPopup",
        "Automation_NarrationPopup",
    }
    for i = 1, #lockPopups do
        local pName = lockPopups[i]
        local okC, ctrl = pcall(ContextPtr.LookUpControl, ContextPtr, "/InGame/" .. pName)
        if okC and ctrl ~= nil and ctrl.IsHidden ~= nil then
            local okH, hidden = pcall(ctrl.IsHidden, ctrl)
            if okH and hidden == false then
                add_state_blocker("CINEMATIC_POPUP", i, pName, true)
            end
        end
    end
end
if UI ~= nil and InterfaceModeTypes ~= nil and UI.GetInterfaceMode ~= nil and InterfaceModeTypes.CINEMATIC ~= nil then
    local okM, curMode = pcall(UI.GetInterfaceMode)
    if okM and curMode == InterfaceModeTypes.CINEMATIC then
        add_state_blocker("CINEMATIC_POPUP", 0, "CINEMATIC_MODE", true)
    end
end

-- 2. Entity-ID helpers (real Civ 6: ONLY emit when official blocker is active; offline mock: direct checks)
if pPlayer ~= nil then
    local cities = safe_call(pPlayer, "GetCities", nil)
    local numCities = 0
    local idleCities = {}
    if cities ~= nil and cities.Members ~= nil then
        for _, city in cities:Members() do
            numCities = numCities + 1
            local bq = safe_call(city, "GetBuildQueue", nil)
            local isIdle = false
            if bq ~= nil and bq.GetSize ~= nil and bq.GetCurrentProductionTypeHash ~= nil then
                if safe_call(bq, "GetSize", 0) == 0 then
                    isIdle = true
                else
                    local h = safe_call(bq, "GetCurrentProductionTypeHash", 0)
                    if h == 0 then
                        pcall(function() if bq.RemoveAt ~= nil then bq:RemoveAt(0) end end)
                        isIdle = true
                    end
                end
            else
                local cur = safe_call_any(bq, {"CurrentProductionType", "CurrentlyBuilding"}, "")
                isIdle = (cur == nil or cur == "" or cur == "NONE")
            end
            if isIdle then
                table.insert(idleCities, {id = city:GetID(), name = safe_call(city, "GetName", "City")})
            end
        end
    end

    if not hasOfficialBlockingAPI then
        -- Offline FakeFireTunerServer fallback (no EndTurnBlockingTypes table in mock)
        if numCities > 0 then
            local pTech = safe_call(pPlayer, "GetTechs", nil)
            local curTech = safe_call(pTech, "GetResearchingTech", -1)
            if pTech ~= nil and (curTech == nil or curTech < 0) then
                add_state_blocker("CHOOSE_TECH", 0, "No active technology selected", true)
            end
            local pCult = safe_call(pPlayer, "GetCulture", nil)
            local curCivic = safe_call(pCult, "GetProgressingCivic", -1)
            if pCult ~= nil and (curCivic == nil or curCivic < 0) then
                add_state_blocker("CHOOSE_CIVIC", 0, "No active civic selected", true)
            end
        end
        for i = 1, #idleCities do
            add_state_blocker("CHOOSE_PRODUCTION", idleCities[i].id, idleCities[i].name, true)
        end
    elseif officialActive["ENDTURN_BLOCKING_PRODUCTION"] then
        -- Real Civ 6: attach exact idle city IDs only when Firaxis actually reports PRODUCTION blocking
        for i = 1, #idleCities do
            add_state_blocker("CHOOSE_PRODUCTION", idleCities[i].id, idleCities[i].name, true)
        end
    end

    local needUnitIds = (not hasOfficialBlockingAPI)
        or officialActive["ENDTURN_BLOCKING_UNITS"]
        or officialActive["ENDTURN_BLOCKING_UNIT_NEEDS_ORDERS"]
        or officialActive["ENDTURN_BLOCKING_STACKED_UNITS"]
    if needUnitIds then
        local units = safe_call(pPlayer, "GetUnits", nil)
        if units ~= nil and units.Members ~= nil then
            for _, unit in units:Members() do
                local needsOrder = false
                if unit.IsReadyToSelect ~= nil then
                    needsOrder = safe_call(unit, "IsReadyToSelect", false)
                else
                    needsOrder = safe_call(unit, "GetMovesRemaining", 0) > 0
                end
                if needsOrder then
                    add_state_blocker(
                        "UNIT_NEEDS_ORDERS",
                        unit:GetID(),
                        tostring(unit:GetX()) .. "," .. tostring(unit:GetY()),
                        false
                    )
                end
            end
        end
    end
end

local canEnd = uiCanEnd
if hasHardBlocker or turnReady == 0 then
    canEnd = 0
end

print("__VIC6_BLOCKERS_BEGIN__")
print("CAN_END|" .. tostring(canEnd))
print("TURN_READY|" .. tostring(turnReady))
for i = 1, #outLines do
    print(outLines[i])
end
print("__VIC6_BLOCKERS_END__")
