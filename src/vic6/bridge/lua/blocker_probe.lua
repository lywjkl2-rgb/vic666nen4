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
local canEnd = 0
if UI ~= nil and UI.CanEndTurn ~= nil then
    local ok, res = pcall(UI.CanEndTurn)
    if ok and res then canEnd = 1 end
end

print("__VIC6_BLOCKERS_BEGIN__")
print("CAN_END|" .. tostring(canEnd))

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
                local isBlocking = safe_call(pNotif, "IsEndTurnBlocking", false) and 1 or 0
                print(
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

-- 1B. Official Firaxis EndTurnBlockingTypes scan (matches ActionPanel.lua!)
if NotificationManager ~= nil and NotificationManager.GetAllEndTurnBlocking ~= nil and EndTurnBlockingTypes ~= nil then
    local okAll, bTypes = pcall(NotificationManager.GetAllEndTurnBlocking, localID)
    if okAll and bTypes ~= nil then
        local rev = {}
        for k, v in pairs(EndTurnBlockingTypes) do
            if type(v) == "number" then rev[v] = k end
        end
        for i = 1, #bTypes do
            local bt = bTypes[i]
            if bt ~= EndTurnBlockingTypes.NO_ENDTURN_BLOCKING then
                local bName = rev[bt] or ("BLOCKING_" .. tostring(bt))
                print("STATE_BLOCKER|" .. safe_str(bName) .. "|0|EndTurnBlocking")
            end
        end
    end
end

-- 2. Direct empire state blocker checks (idle production / tech / civic / idle units)
if pPlayer ~= nil then
    local pTech = safe_call(pPlayer, "GetTechs", nil)
    local curTech = safe_call(pTech, "GetResearchingTech", -1)
    if pTech ~= nil and (curTech == nil or curTech < 0) then
        print("STATE_BLOCKER|CHOOSE_TECH|0|No active technology selected")
    end
    local pCult = safe_call(pPlayer, "GetCulture", nil)
    local curCivic = safe_call(pCult, "GetProgressingCivic", -1)
    if pCult ~= nil and (curCivic == nil or curCivic < 0) then
        print("STATE_BLOCKER|CHOOSE_CIVIC|0|No active civic selected")
    end
    local openPolicySlots = safe_call(pCult, "GetNumPolicySlotsOpen", 0)
    if openPolicySlots > 0 then
        print("STATE_BLOCKER|FILL_CIVIC_SLOT|0|Open policy slots: " .. tostring(openPolicySlots))
    end
    local cities = safe_call(pPlayer, "GetCities", nil)
    if cities ~= nil and cities.Members ~= nil then
        for _, city in cities:Members() do
            local bq = safe_call(city, "GetBuildQueue", nil)
            local cur = safe_call_any(bq, {"CurrentProductionType", "CurrentlyBuilding"}, "")
            if cur == nil or cur == "" or cur == "NONE" then
                print("STATE_BLOCKER|CHOOSE_PRODUCTION|" .. tostring(city:GetID()) .. "|" .. safe_str(safe_call(city, "GetName", "City")))
            end
        end
    end
    local units = safe_call(pPlayer, "GetUnits", nil)
    if units ~= nil and units.Members ~= nil then
        for _, unit in units:Members() do
            if safe_call(unit, "GetMovesRemaining", 0) > 0 then
                print("STATE_BLOCKER|UNIT_NEEDS_ORDERS|" .. tostring(unit:GetID()) .. "|" .. tostring(unit:GetX()) .. "," .. tostring(unit:GetY()))
            end
        end
    end
end

print("__VIC6_BLOCKERS_END__")
