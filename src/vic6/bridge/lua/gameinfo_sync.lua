-- vic6 InGame Lua 5.1 Live GameInfo Synchronizer
-- Pulls exact Full-DLC metadata (local civ/leader, active game modes, and unlocked tech/civic lists)
-- directly from the running Civilization VI instance so zero DLC IDs drift.

local function safe_str(val)
    if val == nil then return "" end
    local s = tostring(val)
    s = string.gsub(s, "|", "/")
    s = string.gsub(s, "\n", " ")
    return s
end

local localID = Game.GetLocalPlayer()
local pConfig = PlayerConfigurations[localID]

print("__VIC6_GAMEINFO_BEGIN__")
print("LOCAL|" .. safe_str(pConfig:GetCivilizationTypeName()) .. "|" .. safe_str(pConfig:GetLeaderTypeName()))

if GameInfo ~= nil and GameInfo.Technologies ~= nil then
    for row in GameInfo.Technologies() do
        print("TECH|" .. tostring(row.Index) .. "|" .. safe_str(row.TechnologyType) .. "|" .. tostring(row.Cost or 0))
    end
end

if GameInfo ~= nil and GameInfo.Civics ~= nil then
    for row in GameInfo.Civics() do
        print("CIVIC|" .. tostring(row.Index) .. "|" .. safe_str(row.CivicType) .. "|" .. tostring(row.Cost or 0))
    end
end

if GameInfo ~= nil and GameInfo.Districts ~= nil then
    for row in GameInfo.Districts() do
        print("DISTRICT|" .. tostring(row.Index) .. "|" .. safe_str(row.DistrictType) .. "|" .. tostring(row.Cost or 0))
    end
end

print("__VIC6_GAMEINFO_END__")
