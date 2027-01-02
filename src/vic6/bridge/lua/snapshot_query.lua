-- vic6 InGame Lua 5.1 Fog-of-War-clean Snapshot Query
-- Strictly compatible with Lua 5.1 (Civ 6 Havok Script InGame UI context & lupa.lua51).
-- SINGLE CHOKE-POINT RULE:
--   * Never emit any plot where pVis:IsRevealed(x, y) is false.
--   * Never emit any foreign unit where pVis:IsVisible(x, y) is false.
--   * Never emit stats for unmet major players (pDiplo:HasMet(pid) == false).

local function safe_str(val)
    if val == nil then return "" end
    local s = tostring(val)
    s = string.gsub(s, "|", "/")
    s = string.gsub(s, "\n", " ")
    s = string.gsub(s, "\r", " ")
    return s
end

local function emit(...)
    local args = {...}
    local out = {}
    for i = 1, #args do
        out[i] = safe_str(args[i])
    end
    print(table.concat(out, "|"))
end

local function bool_int(b)
    if b then return 1 else return 0 end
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

local function safe_static(tbl, fnName, defaultVal, ...)
    if tbl == nil then return defaultVal end
    local fn = tbl[fnName]
    if fn == nil then return defaultVal end
    local ok, res = pcall(fn, ...)
    if not ok or res == nil then return defaultVal end
    return res
end

local function resolve_society_name(raw)
    if raw == nil or raw == "" or raw == -1 then return "" end
    if type(raw) == "string" then return raw end
    if type(raw) == "number" and GameInfo ~= nil and GameInfo.SecretSocieties ~= nil then
        local row = GameInfo.SecretSocieties[raw]
        if row ~= nil and row.SecretSocietyType ~= nil then
            return row.SecretSocietyType
        end
    end
    return ""
end

local localID = Game.GetLocalPlayer()
local pPlayer = Players[localID]
local pVis = PlayersVisibility[localID]
local pDiplo = pPlayer:GetDiplomacy()
local pConfig = PlayerConfigurations[localID]

local width, height = Map.GetGridSize()
local wrapX = safe_static(Map, "IsWrapX", true) and 1 or 0
local wrapY = safe_static(Map, "IsWrapY", false) and 1 or 0

local ssEnabled = 1
local mcEnabled = 1
local gameSpeed = "GAMESPEED_STANDARD"
if GameConfiguration ~= nil then
    if GameConfiguration.GetValue ~= nil then
        if GameConfiguration.GetValue("GAMEMODE_SECRETSOCIETIES") == false then ssEnabled = 0 end
        if GameConfiguration.GetValue("GAMEMODE_MONOPOLIES") == false then mcEnabled = 0 end
    end
    if GameConfiguration.GetGameSpeedType ~= nil then
        local okGs, gsVal = pcall(GameConfiguration.GetGameSpeedType)
        if okGs and gsVal ~= nil then
            if type(gsVal) == "string" and gsVal ~= "" then
                gameSpeed = gsVal
            elseif GameInfo ~= nil and GameInfo.GameSpeeds ~= nil and GameInfo.GameSpeeds[gsVal] ~= nil then
                gameSpeed = GameInfo.GameSpeeds[gsVal].GameSpeedType or gameSpeed
            end
        end
    end
end

print("__VIC6_BEGIN__")

-- 1. META
local curTurn = safe_static(Game, "GetCurrentGameTurn", 1)
local localCiv = safe_call(pConfig, "GetCivilizationTypeName", "CIVILIZATION_GENERIC")
local localLeader = safe_call(pConfig, "GetLeaderTypeName", "LEADER_GENERIC")
emit(
    "META",
    curTurn,
    width,
    height,
    wrapX,
    wrapY,
    localID,
    localCiv,
    localLeader,
    ssEnabled,
    mcEnabled,
    gameSpeed
)

-- 2. EMPIRE PRIVATE STATE
local pTreasury = safe_call(pPlayer, "GetTreasury", nil)
local pTech = safe_call(pPlayer, "GetTechs", nil)
local pCulture = safe_call(pPlayer, "GetCulture", nil)
local pReligion = safe_call(pPlayer, "GetReligion", nil)
local pTrade = safe_call(pPlayer, "GetTrade", nil)
local pGov = safe_call(pPlayer, "GetGovernors", nil)

local gold = safe_call(pTreasury, "GetGoldBalance", 0)
local gpt = safe_call(pTreasury, "GetGoldYield", 0) - safe_call(pTreasury, "GetTotalMaintenance", 0)
local faith = safe_call(pReligion, "GetFaithBalance", 0)
local fpt = safe_call(pReligion, "GetFaithYield", 0)
local spt = safe_call(pTech, "GetScienceYield", 0)
local cpt = safe_call(pCulture, "GetCultureYield", 0)
local favor = safe_call(pPlayer, "GetFavor", 0)

-- Trade routes: real Civ 6 UI exposes GetOutgoingRouteCapacity() on PlayerTrade,
-- and outgoing routes per city via city:GetTrade():GetOutgoingRoutes().
local routesCap = safe_call(pTrade, "GetOutgoingRouteCapacity", 0)
local routesUsed = 0
if pTrade ~= nil and pTrade.CountOutgoingRoutes ~= nil then
    routesUsed = safe_call(pTrade, "CountOutgoingRoutes", 0)
else
    local myCities = safe_call(pPlayer, "GetCities", nil)
    if myCities ~= nil and myCities.Members ~= nil then
        for _, c in myCities:Members() do
            local ct = safe_call(c, "GetTrade", nil)
            local outList = safe_call(ct, "GetOutgoingRoutes", nil)
            if outList ~= nil then
                routesUsed = routesUsed + #outList
            end
        end
    end
end

local govPoints = safe_call(pGov, "GetGovernorPoints", 0) - safe_call(pGov, "GetGovernorPointsSpent", 0)
local pInfluence = safe_call(pPlayer, "GetInfluence", nil)
local envoysUnspent = safe_call(pInfluence, "GetTokensToGive", 0)
local policyCost = safe_call_any(pCulture, {"GetCostToUnlockPolicies", "CostToUnlockPolicies"}, 1)
local openPolicySlots = safe_call(pCulture, "GetNumPolicySlotsOpen", 0)
local policyChangeMade = safe_call(pCulture, "PolicyChangeMade", false)
local civicDoneThisTurn = safe_call(pCulture, "CivicCompletedThisTurn", false)
local unlockedPols = {}
if pCulture ~= nil and GameInfo ~= nil and GameInfo.Policies ~= nil and pCulture.IsPolicyUnlocked ~= nil then
    for row in GameInfo.Policies() do
        local isUnl = safe_call(pCulture, "IsPolicyUnlocked", false, row.Index)
            or (row.Hash ~= nil and safe_call(pCulture, "IsPolicyUnlocked", false, row.Hash))
        local isObs = safe_call(pCulture, "IsPolicyObsolete", false, row.Index)
            or (row.Hash ~= nil and safe_call(pCulture, "IsPolicyObsolete", false, row.Hash))
        if isUnl and not isObs then
            unlockedPols[#unlockedPols + 1] = row.PolicyType
        end
    end
end
local canChangePolicies = bool_int(
    (not policyChangeMade)
    and (#unlockedPols > 0 or pCulture == nil or pCulture.IsPolicyUnlocked == nil)
    and (policyCost == 0 or civicDoneThisTurn or openPolicySlots > 0)
)

local curTech = ""
local curTechIdx = safe_call(pTech, "GetResearchingTech", -1)
if curTechIdx ~= nil and curTechIdx >= 0 and GameInfo.Technologies ~= nil and GameInfo.Technologies[curTechIdx] ~= nil then
    curTech = GameInfo.Technologies[curTechIdx].TechnologyType
end

local curCivic = ""
local curCivicIdx = safe_call(pCulture, "GetProgressingCivic", -1)
if curCivicIdx ~= nil and curCivicIdx >= 0 and GameInfo.Civics ~= nil and GameInfo.Civics[curCivicIdx] ~= nil then
    curCivic = GameInfo.Civics[curCivicIdx].CivicType
end

emit(
    "EMPIRE",
    gold,
    gpt,
    faith,
    fpt,
    spt,
    cpt,
    favor,
    routesUsed,
    routesCap,
    govPoints,
    canChangePolicies,
    curTech,
    curCivic,
    envoysUnspent
)

-- 2A. ERA & ERA SCORE
if Game ~= nil and Game.GetEras ~= nil then
    local okEras, gameEras = pcall(Game.GetEras)
    if okEras and gameEras ~= nil then
        local eraIdx = safe_call(gameEras, "GetCurrentEra", 0)
        local eraType = "ERA_ANCIENT"
        if GameInfo ~= nil and GameInfo.Eras ~= nil and GameInfo.Eras[eraIdx] ~= nil then
            eraType = GameInfo.Eras[eraIdx].EraType or "ERA_ANCIENT"
        end
        local eScore = safe_call(gameEras, "GetPlayerCurrentScore", 0, localID)
        local eDark = safe_call(gameEras, "GetPlayerDarkAgeThreshold", 12, localID)
        local eGold = safe_call(gameEras, "GetPlayerGoldenAgeThreshold", 24, localID)
        local eCountdown = safe_call(gameEras, "GetNextEraCountdown", -1)
        emit("ERA", eraType, eScore, eDark, eGold, eCountdown)
    end
end

-- 2B. GOVERNMENT & POLICIES (exact GovernmentScreen.lua InGame UI APIs)
if pCulture ~= nil then
    local curGovIdx = safe_call(pCulture, "GetCurrentGovernment", -1)
    if curGovIdx ~= nil and curGovIdx >= 0 and GameInfo ~= nil and GameInfo.Governments ~= nil and GameInfo.Governments[curGovIdx] ~= nil then
        emit("GOV", GameInfo.Governments[curGovIdx].GovernmentType)
    end
    local numSlots = safe_call(pCulture, "GetNumPolicySlots", 0)
    if numSlots > 0 and GameInfo ~= nil and GameInfo.Policies ~= nil then
        local activePols = {}
        for sIdx = 0, numSlots - 1 do
            local pId = safe_call(pCulture, "GetSlotPolicy", -1, sIdx)
            if pId ~= nil and pId >= 0 and GameInfo.Policies[pId] ~= nil then
                activePols[#activePols + 1] = GameInfo.Policies[pId].PolicyType
            end
        end
        if #activePols > 0 then
            emit("POL_ACTIVE", table.concat(activePols, ","))
        end
    end
    if #unlockedPols > 0 then
        emit("POL_UNLOCKED", table.concat(unlockedPols, ","))
    end
end

-- 2C. TECH & CIVIC COMPLETION / RESEARCHABILITY / EUREKA STATE
if pTech ~= nil and GameInfo ~= nil and GameInfo.Technologies ~= nil and pTech.HasTech ~= nil then
    for row in GameInfo.Technologies() do
        local idx = row.Index
        local done = safe_call(pTech, "HasTech", false, idx)
        local canRes = (not done) and safe_call(pTech, "CanResearch", false, idx)
        local prog = safe_call(pTech, "GetResearchProgress", 0, idx)
        if done or canRes or prog > 0 then
            local cost = safe_call(pTech, "GetResearchCost", row.Cost or 50, idx)
            local boosted = safe_call(pTech, "HasBoostBeenTriggered", false, idx)
            emit("TECH", row.TechnologyType, bool_int(done), bool_int(canRes), bool_int(boosted), prog, cost)
        end
    end
end

if pCulture ~= nil and GameInfo ~= nil and GameInfo.Civics ~= nil and pCulture.HasCivic ~= nil then
    for row in GameInfo.Civics() do
        local idx = row.Index
        local done = safe_call(pCulture, "HasCivic", false, idx)
        local canProg = (not done) and safe_call(pCulture, "CanProgress", false, idx)
        local prog = safe_call(pCulture, "GetCulturalProgress", 0, idx)
        if done or canProg or prog > 0 then
            local cost = safe_call(pCulture, "GetCultureCost", row.Cost or 40, idx)
            local boosted = safe_call(pCulture, "HasBoostBeenTriggered", false, idx)
            emit("CIVIC", row.CivicType, bool_int(done), bool_int(canProg), bool_int(boosted), prog, cost)
        end
    end
end

-- 3. SECRET SOCIETIES STATE (if enabled)
if ssEnabled == 1 and pGov ~= nil then
    local joinedRaw = safe_call(pGov, "GetSecretSociety", nil)
    local joined = resolve_society_name(joinedRaw)
    local discovered = {}
    if pGov.GetDiscoveredSecretSocieties ~= nil then
        local d = safe_call(pGov, "GetDiscoveredSecretSocieties", nil)
        if d ~= nil then
            for i = 1, #d do
                local nm = resolve_society_name(d[i])
                if nm ~= "" then discovered[#discovered + 1] = nm end
            end
        end
    elseif GameInfo ~= nil and GameInfo.SecretSocieties ~= nil and pGov.IsSecretSocietyVisible ~= nil then
        for row in GameInfo.SecretSocieties() do
            if safe_call(pGov, "IsSecretSocietyVisible", false, row.Index) then
                discovered[#discovered + 1] = row.SecretSocietyType
            end
        end
    end
    local promoLvl = safe_call(pGov, "GetSecretSocietyLevel", 0)
    if joined ~= "" or #discovered > 0 then
        emit("SS", joined, promoLvl, table.concat(discovered, ","))
    end
end

-- 4. MONOPOLIES & CORPORATIONS LUXURY COUNTS (explicit API if available; plot-derived fallback below)
local emittedLux = false
if mcEnabled == 1 and pPlayer.GetLuxuryMonopolies ~= nil then
    local luxRows = safe_call(pPlayer, "GetLuxuryMonopolies", nil)
    if luxRows ~= nil then
        for i = 1, #luxRows do
            local r = luxRows[i]
            emit(
                "LUX",
                r.resource_type,
                r.owned_improved or 0,
                r.owned_total or 0,
                r.world_total or 0,
                bool_int(r.has_industry),
                bool_int(r.has_corporation),
                r.products_created or 0
            )
            emittedLux = true
        end
    end
end

-- 5. MET PLAYERS & MET CITY-STATES (STRICT: unmet players never emit stats!)
local allPlayerIDs = PlayerManager.GetAliveIDs()
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local pc = PlayerConfigurations[pid]
    local isMajor = safe_call(pp, "IsMajor", false)
    local civLevel = safe_call(pc, "GetCivilizationLevelTypeName", "")
    local isCityState = (not isMajor) and (civLevel == "CIVILIZATION_LEVEL_CITY_STATE")
    local isMet = (pid == localID) or safe_call(pDiplo, "HasMet", false, pid)
    if (isMajor or isCityState) and isMet then
        local pStats = safe_call(pp, "GetStats", nil)
        local mil = safe_call(pStats, "GetMilitaryStrength", 0)
        local pspt = safe_call(safe_call(pp, "GetTechs", nil), "GetScienceYield", 0)
        local pcpt = safe_call(safe_call(pp, "GetCulture", nil), "GetCultureYield", 0)
        local pfpt = safe_call(safe_call(pp, "GetReligion", nil), "GetFaithYield", 0)
        local nCities = safe_call(safe_call(pp, "GetCities", nil), "GetCount", 0)
        local atWar = bool_int(pid ~= localID and safe_call(pDiplo, "IsAtWarWith", false, pid))
        local isFriend = bool_int(pid ~= localID and safe_call(pDiplo, "HasDeclaredFriendship", false, pid))
        local delegSent = bool_int(pid ~= localID and safe_call(pDiplo, "HasDelegationAt", false, pid))
        local obToUs = bool_int(pid ~= localID and safe_call(pDiplo, "HasOpenBordersFrom", false, pid))
        local obFromUs = bool_int(pid ~= localID and safe_call(safe_call(pp, "GetDiplomacy", nil), "HasOpenBordersFrom", false, localID))
        local soc = ""
        if isMajor and ssEnabled == 1 then
            soc = resolve_society_name(safe_call(safe_call(pp, "GetGovernors", nil), "GetSecretSociety", nil))
        end
        emit(
            "PLAYER",
            pid,
            safe_call(pc, "GetCivilizationTypeName", "CIVILIZATION_GENERIC"),
            safe_call(pc, "GetLeaderTypeName", "LEADER_GENERIC"),
            1,
            mil,
            pspt,
            pcpt,
            pfpt,
            nCities,
            atWar,
            isFriend,
            delegSent,
            soc,
            bool_int(isMajor),
            bool_int(isCityState),
            obToUs,
            obFromUs
        )
    end
end

-- 6. REVEALED / VISIBLE MAP PLOTS (STRICT SINGLE CHOKE-POINT + DELTA CACHE!)
do
    local luxMap = {}
    local cacheKey = tostring(localID) .. ":" .. tostring(width) .. "x" .. tostring(height)
        .. ":" .. tostring(localCiv) .. ":" .. tostring(localLeader)
    local useDelta = (_G.__VIC6_DELTA_MODE == true)
        and (_G.__VIC6_TILE_CACHE ~= nil)
        and (_G.__VIC6_TILE_CACHE_KEY == cacheKey)
        and ((_G.__VIC6_TILE_CACHE_TURN or -1) <= curTurn)
        and (curTurn > 1 or _G.__VIC6_TILE_CACHE_TURN == curTurn)
    if not useDelta then
        _G.__VIC6_TILE_CACHE = {}
        _G.__VIC6_STATIC_TILES = {}
        _G.__VIC6_TILE_CACHE_KEY = cacheKey
    end
    _G.__VIC6_TILE_CACHE_TURN = curTurn
    local tileCache = _G.__VIC6_TILE_CACHE
    local staticCache = _G.__VIC6_STATIC_TILES
    emit("DELTA", useDelta and 1 or 0)

    for y = 0, height - 1 do
        for x = 0, width - 1 do
            if pVis:IsRevealed(x, y) then
                local plot = Map.GetPlot(x, y)
                if plot ~= nil then
                    local plotIdx = y * width + x
                    local visTag = pVis:IsVisible(x, y) and "VISIBLE" or "REVEALED"

                    -- Cache immutable static plot geometry (terrain, hills, mountain, river) per match
                    local st = staticCache[plotIdx]
                    if st == nil then
                        local tInfo = GameInfo.Terrains[plot:GetTerrainType()]
                        local tName = tInfo ~= nil and tInfo.TerrainType or "TERRAIN_GRASS"
                        st = {
                            tName,
                            bool_int(safe_call(plot, "IsHills", false)),
                            bool_int(safe_call(plot, "IsMountain", false)),
                            bool_int(safe_call(plot, "IsRiver", false)),
                        }
                        staticCache[plotIdx] = st
                    end
                    local terrainName = st[1]
                    local isHills = st[2]
                    local isMountain = st[3]
                    local isRiver = st[4]
                    local isWater = bool_int(safe_call(plot, "IsWater", false))
                    local isFresh = bool_int(safe_call(plot, "IsFreshWater", false))

                    local featIdx = plot:GetFeatureType()
                    local featName = ""
                    if featIdx ~= nil and featIdx >= 0 and GameInfo.Features[featIdx] ~= nil then
                        featName = GameInfo.Features[featIdx].FeatureType
                    end
                    local resIdx = plot:GetResourceType()
                    local resName = ""
                    local isLuxRes = false
                    if resIdx ~= nil and resIdx >= 0 and GameInfo.Resources[resIdx] ~= nil then
                        local rRow = GameInfo.Resources[resIdx]
                        resName = rRow.ResourceType
                        isLuxRes = (rRow.ResourceClassType == "RESOURCECLASS_LUXURY")
                    end
                    local impIdx = plot:GetImprovementType()
                    local impName = ""
                    if impIdx ~= nil and impIdx >= 0 and GameInfo.Improvements[impIdx] ~= nil then
                        impName = GameInfo.Improvements[impIdx].ImprovementType
                    end
                    local distIdx = plot:GetDistrictType()
                    local distName = ""
                    if distIdx ~= nil and distIdx >= 0 and GameInfo.Districts[distIdx] ~= nil then
                        distName = GameInfo.Districts[distIdx].DistrictType
                    end
                    local owner = plot:GetOwner()
                    if owner == nil then owner = -1 end

                    -- FoW-clean plot-derived Monopolies tally (always runs across all revealed tiles!)
                    if mcEnabled == 1 and not emittedLux and isLuxRes and resName ~= "" then
                        local entry = luxMap[resName]
                        if entry == nil then
                            entry = {imp = 0, owned = 0, world = 0, ind = 0, corp = 0}
                            luxMap[resName] = entry
                        end
                        entry.world = entry.world + 1
                        if owner == localID then
                            entry.owned = entry.owned + 1
                            if impName ~= "" then entry.imp = entry.imp + 1 end
                            if impName == "IMPROVEMENT_INDUSTRY" then entry.ind = 1 end
                            if impName == "IMPROVEMENT_CORPORATION" then entry.corp = 1 end
                        end
                    end

                    local tileSig = visTag .. "|" .. terrainName .. "|" .. featName
                        .. "|" .. isHills .. "|" .. isMountain .. "|" .. isWater
                        .. "|" .. isFresh .. "|" .. isRiver .. "|" .. resName
                        .. "|" .. impName .. "|" .. distName .. "|" .. tostring(owner)
                    if (not useDelta) or (tileCache[plotIdx] ~= tileSig) then
                        tileCache[plotIdx] = tileSig
                        emit(
                            "TILE",
                            x,
                            y,
                            visTag,
                            terrainName,
                            featName,
                            isHills,
                            isMountain,
                            isWater,
                            isFresh,
                            isRiver,
                            resName,
                            impName,
                            distName,
                            owner
                        )
                    end
                end
            end
        end
    end

    if mcEnabled == 1 and not emittedLux then
        for resName, e in pairs(luxMap) do
            if e.owned > 0 then
                emit("LUX", resName, e.imp, e.owned, e.world, e.ind, e.corp, 0)
            end
        end
    end
end

-- Build production Hash -> canonical TypeName lookup table ONCE per Lua state (saves ~400 GameInfo rows/turn)
local prodHashMap = _G.__VIC6_PROD_HASH_MAP
if prodHashMap == nil then
    prodHashMap = {}
    if GameInfo ~= nil then
        local function fill_hash(tbl, field)
            if tbl == nil then return end
            pcall(function()
                for r in tbl() do
                    if r.Hash ~= nil and r[field] ~= nil then
                        prodHashMap[r.Hash] = r[field]
                    end
                end
            end)
        end
        fill_hash(GameInfo.Units, "UnitType")
        fill_hash(GameInfo.Buildings, "BuildingType")
        fill_hash(GameInfo.Districts, "DistrictType")
        fill_hash(GameInfo.Projects, "ProjectType")
    end
    _G.__VIC6_PROD_HASH_MAP = prodHashMap
end

-- 7. MY CITIES + REVEALED FOREIGN CITIES
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local cities = safe_call(pp, "GetCities", nil)
    if cities ~= nil and cities.Members ~= nil then
        for _, city in cities:Members() do
            local cx = city:GetX()
            local cy = city:GetY()
            -- Choke-point: valid map coords only; own cities always emitted, foreign ONLY if revealed!
            if cx ~= nil and cy ~= nil and cx >= 0 and cy >= 0 and cx < width and cy < height
                and (pid == localID or pVis:IsRevealed(cx, cy)) then
                local pop = safe_call(city, "GetPopulation", 1)
                local isCap = bool_int(safe_call(city, "IsCapital", false))
                local curProd = ""
                local prodProg = 0
                local prodCost = 0
                local amenities = 0
                local amenitiesNeeded = 0
                local loyalty = 100
                local loyaltyPT = 20
                local builtDistricts = ""
                local builtBuildings = ""
                if pid == localID then
                    local bq = safe_call(city, "GetBuildQueue", nil)
                    if bq ~= nil then
                        if bq.GetSize ~= nil and bq.GetCurrentProductionTypeHash ~= nil then
                            if safe_call(bq, "GetSize", 0) > 0 then
                                local h = safe_call(bq, "GetCurrentProductionTypeHash", 0)
                                if h == 0 then
                                    pcall(function() if bq.RemoveAt ~= nil then bq:RemoveAt(0) end end)
                                    curProd = ""
                                else
                                    curProd = prodHashMap[h] or safe_call_any(bq, {"CurrentProductionType", "CurrentlyBuilding"}, "")
                                end
                            end
                        else
                            curProd = safe_call_any(bq, {"CurrentProductionType", "CurrentlyBuilding"}, "")
                        end
                        if curProd == "NONE" then curProd = "" end
                        prodProg = safe_call(bq, "GetProductionProgress", 0)
                        prodCost = safe_call(bq, "GetProductionCost", 0)
                    end
                    local growth = safe_call(city, "GetGrowth", nil)
                    amenities = safe_call(growth, "GetAmenities", 0)
                    amenitiesNeeded = safe_call(growth, "GetAmenitiesNeeded", 0)
                    local cult = safe_call(city, "GetCulturalIdentity", nil)
                    if cult ~= nil then
                        loyalty = safe_call(cult, "GetLoyalty", 100)
                        loyaltyPT = safe_call(cult, "GetLoyaltyPerTurn", 20)
                    end
                    local cDists = safe_call(city, "GetDistricts", nil)
                    if cDists ~= nil and cDists.Members ~= nil and GameInfo ~= nil and GameInfo.Districts ~= nil then
                        local dList = {}
                        pcall(function()
                            for _, d in cDists:Members() do
                                local dInfo = GameInfo.Districts[d:GetType()]
                                if dInfo ~= nil and dInfo.DistrictType ~= "DISTRICT_CITY_CENTER" then
                                    dList[#dList + 1] = dInfo.DistrictType
                                end
                            end
                        end)
                        builtDistricts = table.concat(dList, ",")
                    end
                    local cBldgs = safe_call(city, "GetBuildings", nil)
                    if cBldgs ~= nil and cBldgs.HasBuilding ~= nil and GameInfo ~= nil and GameInfo.Buildings ~= nil then
                        local bList = {}
                        pcall(function()
                            for bRow in GameInfo.Buildings() do
                                if cBldgs:HasBuilding(bRow.Index) then
                                    bList[#bList + 1] = bRow.BuildingType
                                end
                            end
                        end)
                        builtBuildings = table.concat(bList, ",")
                    end
                end
                emit(
                    "CITY",
                    city:GetID(),
                    pid,
                    safe_call(city, "GetName", "City"),
                    cx,
                    cy,
                    isCap,
                    pop,
                    curProd,
                    prodProg,
                    prodCost,
                    amenities,
                    amenitiesNeeded,
                    loyalty,
                    loyaltyPT,
                    builtDistricts,
                    builtBuildings
                )
            end
        end
    end
end

-- 8. MY UNITS + STRICTLY VISIBLE ENEMY UNITS (NEVER FOGGED OR OFF-MAP/IN-TRANSIT UNITS!)
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local units = safe_call(pp, "GetUnits", nil)
    if units ~= nil and units.Members ~= nil then
        for _, unit in units:Members() do
            local ux = unit:GetX()
            local uy = unit:GetY()
            -- Choke-point: skip off-map units (e.g. Spies in transit at -9999,-9999); foreign ONLY if VISIBLE!
            if ux ~= nil and uy ~= nil and ux >= 0 and uy >= 0 and ux < width and uy < height
                and (pid == localID or pVis:IsVisible(ux, uy)) then
                local uInfo = GameInfo.Units[unit:GetType()]
                local uType = uInfo ~= nil and uInfo.UnitType or "UNIT_WARRIOR"
                local cs = safe_call(unit, "GetCombat", 0)
                local rs = safe_call(unit, "GetRangedCombat", 0)
                local hp = safe_call(unit, "GetMaxDamage", 100) - safe_call(unit, "GetDamage", 0)
                local moves = safe_call(unit, "GetMovesRemaining", 0)
                local maxMoves = safe_call(unit, "GetMaxMoves", 2)
                local charges = safe_call(unit, "GetBuildCharges", 0)
                local isCiv = bool_int(cs == 0 and rs == 0)
                emit(
                    "UNIT",
                    unit:GetID(),
                    pid,
                    uType,
                    ux,
                    uy,
                    hp,
                    cs,
                    rs,
                    moves,
                    maxMoves,
                    charges,
                    isCiv
                )
            end
        end
    end
end

print("__VIC6_END__")
