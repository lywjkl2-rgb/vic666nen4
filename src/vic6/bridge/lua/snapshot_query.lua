-- vic6 InGame Lua 5.1 Fog-of-War-clean Snapshot Query
-- Strictly compatible with Lua 5.1 (Civ 6 Havok Script & lupa.lua51).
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

local localID = Game.GetLocalPlayer()
local pPlayer = Players[localID]
local pVis = PlayersVisibility[localID]
local pDiplo = pPlayer:GetDiplomacy()
local pConfig = PlayerConfigurations[localID]

local width, height = Map.GetGridSize()
local wrapX = Map.IsWrapX() and 1 or 0
local wrapY = Map.IsWrapY() and 1 or 0

local ssEnabled = 1
local mcEnabled = 1
if GameConfiguration ~= nil and GameConfiguration.GetValue ~= nil then
    if GameConfiguration.GetValue("GAMEMODE_SECRETSOCIETIES") == false then ssEnabled = 0 end
    if GameConfiguration.GetValue("GAMEMODE_MONOPOLIES") == false then mcEnabled = 0 end
end

print("__VIC6_BEGIN__")

-- 1. META
emit(
    "META",
    Game.GetCurrentGameTurn(),
    width,
    height,
    wrapX,
    wrapY,
    localID,
    pConfig:GetCivilizationTypeName(),
    pConfig:GetLeaderTypeName(),
    ssEnabled,
    mcEnabled
)

-- 2. EMPIRE PRIVATE STATE
local pTreasury = pPlayer:GetTreasury()
local pTech = pPlayer:GetTechs()
local pCulture = pPlayer:GetCulture()
local pReligion = pPlayer:GetReligion()
local pTrade = pPlayer:GetTrade()
local pGov = pPlayer:GetGovernors()

local gold = pTreasury:GetGoldBalance()
local gpt = pTreasury:GetGoldYield() - pTreasury:GetTotalMaintenance()
local faith = pReligion:GetFaithBalance()
local fpt = pReligion:GetFaithYield()
local spt = pTech:GetScienceYield()
local cpt = pCulture:GetCultureYield()
local favor = pPlayer:GetFavor()
local routesUsed = pTrade:CountOutgoingRoutes()
local routesCap = pTrade:GetOutgoingRouteCapacity()
local govPoints = pGov:GetGovernorPoints() - pGov:GetGovernorPointsSpent()
local canChangePolicies = bool_int(pCulture:CostToUnlockPolicies() == 0)

local curTech = ""
local curTechIdx = pTech:GetResearchingTech()
if curTechIdx ~= nil and curTechIdx >= 0 and GameInfo.Technologies[curTechIdx] ~= nil then
    curTech = GameInfo.Technologies[curTechIdx].TechnologyType
end

local curCivic = ""
local curCivicIdx = pCulture:GetProgressingCivic()
if curCivicIdx ~= nil and curCivicIdx >= 0 and GameInfo.Civics[curCivicIdx] ~= nil then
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
    curCivic
)

-- 3. SECRET SOCIETIES STATE (if enabled)
if ssEnabled == 1 and pGov.GetSecretSociety ~= nil then
    local joined = pGov:GetSecretSociety() or ""
    local discoveredList = ""
    if pGov.GetDiscoveredSecretSocieties ~= nil then
        local d = pGov:GetDiscoveredSecretSocieties()
        if d ~= nil then
            discoveredList = table.concat(d, ",")
        end
    end
    local promoLvl = 0
    if pGov.GetSecretSocietyLevel ~= nil then
        promoLvl = pGov:GetSecretSocietyLevel() or 0
    end
    emit("SS", joined, promoLvl, discoveredList)
end

-- 4. MONOPOLIES & CORPORATIONS LUXURY COUNTS (if enabled)
if mcEnabled == 1 and pPlayer.GetLuxuryMonopolies ~= nil then
    local luxRows = pPlayer:GetLuxuryMonopolies()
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
        end
    end
end

-- 5. MET PLAYERS (STRICT: unmet major players never emit stats!)
local allPlayerIDs = PlayerManager.GetAliveIDs()
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local pc = PlayerConfigurations[pid]
    local isMajor = pp:IsMajor()
    local isMet = (pid == localID) or pDiplo:HasMet(pid)
    if isMajor and isMet then
        local pStats = pp:GetStats()
        local mil = pStats:GetMilitaryStrength()
        local pspt = pp:GetTechs():GetScienceYield()
        local pcpt = pp:GetCulture():GetCultureYield()
        local pfpt = pp:GetReligion():GetFaithYield()
        local nCities = pp:GetCities():GetCount()
        local atWar = bool_int(pid ~= localID and pDiplo:IsAtWarWith(pid))
        local isFriend = bool_int(pid ~= localID and pDiplo:HasDeclaredFriendship(pid))
        local delegSent = bool_int(pid ~= localID and pDiplo:HasDelegationAt(pid))
        local soc = ""
        if ssEnabled == 1 and pp:GetGovernors().GetSecretSociety ~= nil then
            soc = pp:GetGovernors():GetSecretSociety() or ""
        end
        emit(
            "PLAYER",
            pid,
            pc:GetCivilizationTypeName(),
            pc:GetLeaderTypeName(),
            1,
            mil,
            pspt,
            pcpt,
            pfpt,
            nCities,
            atWar,
            isFriend,
            delegSent,
            soc
        )
    end
end

-- 6. REVEALED / VISIBLE MAP PLOTS (STRICT SINGLE CHOKE-POINT!)
for y = 0, height - 1 do
    for x = 0, width - 1 do
        if pVis:IsRevealed(x, y) then
            local plot = Map.GetPlot(x, y)
            if plot ~= nil then
                local visTag = pVis:IsVisible(x, y) and "VISIBLE" or "REVEALED"
                local tInfo = GameInfo.Terrains[plot:GetTerrainType()]
                local terrainName = tInfo ~= nil and tInfo.TerrainType or "TERRAIN_GRASS"
                local featIdx = plot:GetFeatureType()
                local featName = ""
                if featIdx ~= nil and featIdx >= 0 and GameInfo.Features[featIdx] ~= nil then
                    featName = GameInfo.Features[featIdx].FeatureType
                end
                local resIdx = plot:GetResourceType()
                local resName = ""
                if resIdx ~= nil and resIdx >= 0 and GameInfo.Resources[resIdx] ~= nil then
                    resName = GameInfo.Resources[resIdx].ResourceType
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
                emit(
                    "TILE",
                    x,
                    y,
                    visTag,
                    terrainName,
                    featName,
                    bool_int(plot:IsHills()),
                    bool_int(plot:IsMountain()),
                    bool_int(plot:IsWater()),
                    bool_int(plot:IsFreshWater()),
                    bool_int(plot:IsRiver()),
                    resName,
                    impName,
                    distName,
                    owner
                )
            end
        end
    end
end

-- 7. MY CITIES + REVEALED FOREIGN CITIES
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local cities = pp:GetCities()
    if cities ~= nil then
        for _, city in cities:Members() do
            local cx = city:GetX()
            local cy = city:GetY()
            -- Choke-point: own cities always emitted; foreign cities ONLY if plot is revealed!
            if pid == localID or pVis:IsRevealed(cx, cy) then
                local pop = city:GetPopulation()
                local isCap = bool_int(city:IsCapital())
                local curProd = ""
                local prodProg = 0
                local prodCost = 0
                local amenities = 0
                local amenitiesNeeded = 0
                local loyalty = 100
                local loyaltyPT = 20
                if pid == localID then
                    local bq = city:GetBuildQueue()
                    curProd = bq:CurrentProductionType() or ""
                    prodProg = bq:GetProductionProgress() or 0
                    prodCost = bq:GetProductionCost() or 0
                    local growth = city:GetGrowth()
                    amenities = growth:GetAmenities() or 0
                    amenitiesNeeded = growth:GetAmenitiesNeeded() or 0
                    local cult = city:GetCulturalIdentity()
                    if cult ~= nil then
                        loyalty = cult:GetLoyalty() or 100
                        loyaltyPT = cult:GetLoyaltyPerTurn() or 20
                    end
                end
                emit(
                    "CITY",
                    city:GetID(),
                    pid,
                    city:GetName(),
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
                    loyaltyPT
                )
            end
        end
    end
end

-- 8. MY UNITS + STRICTLY VISIBLE ENEMY UNITS (NEVER FOGGED UNITS!)
for i = 1, #allPlayerIDs do
    local pid = allPlayerIDs[i]
    local pp = Players[pid]
    local units = pp:GetUnits()
    if units ~= nil then
        for _, unit in units:Members() do
            local ux = unit:GetX()
            local uy = unit:GetY()
            -- Choke-point: foreign units ONLY if plot is currently VISIBLE (not merely REVEALED)!
            if pid == localID or pVis:IsVisible(ux, uy) then
                local uInfo = GameInfo.Units[unit:GetType()]
                local uType = uInfo ~= nil and uInfo.UnitType or "UNIT_WARRIOR"
                local cs = unit:GetCombat() or 0
                local rs = unit:GetRangedCombat() or 0
                local hp = (unit:GetMaxDamage() or 100) - (unit:GetDamage() or 0)
                local moves = unit:GetMovesRemaining() or 0
                local maxMoves = unit:GetMaxMoves() or 2
                local charges = unit:GetBuildCharges() or 0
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
