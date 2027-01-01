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

local localID = Game.GetLocalPlayer()
local pPlayer = Players[localID]
local canEnd = 0
if UI ~= nil and UI.CanEndTurn ~= nil and UI.CanEndTurn() then
    canEnd = 1
end

print("__VIC6_BLOCKERS_BEGIN__")
print("CAN_END|" .. tostring(canEnd))

-- 1. Active end-turn blocking notifications
if NotificationManager ~= nil and NotificationManager.GetList ~= nil then
    local notifIDs = NotificationManager.GetList(localID)
    if notifIDs ~= nil then
        for i = 1, #notifIDs do
            local nid = notifIDs[i]
            local pNotif = NotificationManager.Find(localID, nid)
            if pNotif ~= nil and not pNotif:IsDismissed() then
                local nTypeName = ""
                if pNotif.GetTypeName ~= nil then
                    nTypeName = pNotif:GetTypeName() or ""
                end
                local msg = ""
                if pNotif.GetMessage ~= nil then
                    msg = pNotif:GetMessage() or ""
                end
                local isBlocking = 0
                if pNotif.IsEndTurnBlocking ~= nil and pNotif:IsEndTurnBlocking() then
                    isBlocking = 1
                end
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

-- 2. Direct empire state blocker checks (idle production / tech / civic / idle units)
if pPlayer ~= nil then
    local pTech = pPlayer:GetTechs()
    if pTech ~= nil and (pTech:GetResearchingTech() == nil or pTech:GetResearchingTech() < 0) then
        print("STATE_BLOCKER|CHOOSE_TECH|0|No active technology selected")
    end
    local pCult = pPlayer:GetCulture()
    if pCult ~= nil and (pCult:GetProgressingCivic() == nil or pCult:GetProgressingCivic() < 0) then
        print("STATE_BLOCKER|CHOOSE_CIVIC|0|No active civic selected")
    end
    local cities = pPlayer:GetCities()
    if cities ~= nil then
        for _, city in cities:Members() do
            local bq = city:GetBuildQueue()
            local cur = bq ~= nil and bq:CurrentProductionType() or ""
            if cur == nil or cur == "" then
                print("STATE_BLOCKER|CHOOSE_PRODUCTION|" .. tostring(city:GetID()) .. "|" .. safe_str(city:GetName()))
            end
        end
    end
    local units = pPlayer:GetUnits()
    if units ~= nil then
        for _, unit in units:Members() do
            if (unit:GetMovesRemaining() or 0) > 0 then
                print("STATE_BLOCKER|UNIT_NEEDS_ORDERS|" .. tostring(unit:GetID()) .. "|" .. tostring(unit:GetX()) .. "," .. tostring(unit:GetY()))
            end
        end
    end
end

print("__VIC6_BLOCKERS_END__")
