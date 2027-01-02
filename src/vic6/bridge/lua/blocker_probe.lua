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
if NotificationManager ~= nil and EndTurnBlockingTypes ~= nil then
    local rev = {}
    for k, v in pairs(EndTurnBlockingTypes) do
        if type(v) == "number" then rev[v] = k end
    end
    local noBlock = EndTurnBlockingTypes.NO_ENDTURN_BLOCKING
    if NotificationManager.GetFirstEndTurnBlocking ~= nil then
        local okFirst, firstBt = pcall(NotificationManager.GetFirstEndTurnBlocking, localID)
        if okFirst and firstBt ~= nil and firstBt ~= noBlock then
            local bName = rev[firstBt] or ("BLOCKING_" .. tostring(firstBt))
            add_state_blocker(bName, 0, "FirstEndTurnBlocking", true)
        end
    end
    if NotificationManager.GetAllEndTurnBlocking ~= nil then
        local okAll, bTypes = pcall(NotificationManager.GetAllEndTurnBlocking, localID)
        if okAll and bTypes ~= nil then
            for i = 1, #bTypes do
                local bt = bTypes[i]
                if bt ~= nil and bt ~= noBlock then
                    local bName = rev[bt] or ("BLOCKING_" .. tostring(bt))
                    add_state_blocker(bName, 0, "EndTurnBlocking", true)
                end
            end
        end
    end
end

-- 1C. Open AI Diplomacy sessions (Leader screen / deal / promise holds ACTION_ENDTURN!)
if DiplomacyManager ~= nil and DiplomacyManager.FindOpenSessionID ~= nil and PlayerManager ~= nil and PlayerManager.GetAliveMajorIDs ~= nil then
    local okMaj, majIDs = pcall(PlayerManager.GetAliveMajorIDs)
    if okMaj and majIDs ~= nil then
        for i = 1, #majIDs do
            local otherID = majIDs[i]
            if otherID ~= localID then
                local okSid, sid = pcall(DiplomacyManager.FindOpenSessionID, localID, otherID)
                if okSid and sid ~= nil and sid >= 0 then
                    add_state_blocker("DIPLOMACY_SESSION", sid, tostring(otherID), true)
                end
            end
        end
    end
end

-- 1D. Locking Cinematic Popups (WonderBuilt/NaturalWonder/NaturalDisaster/ProjectBuilt/RockBandMovie)
if ContextPtr ~= nil and ContextPtr.LookUpControl ~= nil then
    local lockPopups = {
        "WonderBuiltPopup",
        "NaturalWonderPopup",
        "NaturalDisasterPopup",
        "ProjectBuiltPopup",
        "RockBandMoviePopup",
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

-- 1E. World Congress active session check (Gathering Storm)
if Game ~= nil and Game.GetWorldCongress ~= nil then
    local okWC, wc = pcall(Game.GetWorldCongress)
    if okWC and wc ~= nil and safe_call(wc, "IsInSession", false) then
        add_state_blocker("ENDTURN_BLOCKING_WORLD_CONGRESS_SESSION", 0, "WorldCongress in session", true)
    end
end

-- 1F. Era Commemoration / Dedication check (Gathering Storm / Rise & Fall)
if Game ~= nil and Game.GetEras ~= nil then
    local okEras, gameEras = pcall(Game.GetEras)
    if okEras and gameEras ~= nil then
        local curEra = safe_call(gameEras, "GetCurrentEra", 0)
        local allowed = safe_call(gameEras, "GetPlayerNumAllowedCommemorations", 0, localID)
        if curEra > 0 and allowed > 0 then
            local active = safe_call(gameEras, "GetPlayerActiveCommemorations", nil, localID)
            local choices = safe_call(gameEras, "GetPlayerCommemorateChoices", nil, localID)
            local activeCount = (active ~= nil) and #active or 0
            local choiceCount = (choices ~= nil) and #choices or 0
            if choiceCount > 0 and activeCount < allowed then
                add_state_blocker(
                    "ENDTURN_BLOCKING_COMMEMORATION_AVAILABLE",
                    0,
                    "Dedication choices=" .. tostring(choiceCount) .. " allowed=" .. tostring(allowed),
                    true
                )
            end
        end
    end
end

-- 2. Direct empire state blocker checks (idle production / tech / civic / policies / ready units)
if pPlayer ~= nil then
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
    local openPolicySlots = safe_call(pCult, "GetNumPolicySlotsOpen", 0)
    if openPolicySlots > 0 then
        add_state_blocker("FILL_CIVIC_SLOT", 0, "Open policy slots: " .. tostring(openPolicySlots), true)
    end
    local cities = safe_call(pPlayer, "GetCities", nil)
    if cities ~= nil and cities.Members ~= nil then
        for _, city in cities:Members() do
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
                add_state_blocker("CHOOSE_PRODUCTION", city:GetID(), safe_call(city, "GetName", "City"), true)
            end
        end
    end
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
