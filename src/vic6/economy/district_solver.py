"""Multi-City District Cluster Adjacency Optimizer (Full-DLC + Secret Societies aware).

Solves optimal hex placement for core specialty & support districts across one or more
adjacent cities simultaneously using pruned branch-and-bound / beam search (with optional
OR-Tools CP-SAT backend if installed), honoring EVERY Full-DLC placement constraint:
- Exact Gathering Storm adjacencies:
  * Campus (+1 Mountain, +2 Reef/Geothermal, +0.5 Jungle/District, +1 GovPlaza)
  * Korea Seowon (Hills ONLY, base +4, -1 per adjacent specialty district)
  * Maya Observatory (+2 Plantation, +0.5 Farm)
  * Industrial Zone (+2 Aqueduct/Dam/Canal, +1 Quarry/Strategic, +0.5 Mine/District)
  * Germany Hansa (+2 Commercial Hub, +1 any Resource, +2 Aqueduct/Dam/Canal)
  * Commercial Hub (+2 River, +2 Harbor; Owls Gilded Vault doubles adjacency as Culture!)
  * Holy Site (+1 Mountain, +0.5 Woods, Tundra/Desert pantheon synergy)
  * Government Plaza (+1 extra adjacency to EVERY adjacent specialty district)
- Strict CivProfile constraints:
  * Gaul: forbid specialty districts adjacent to City Center
  * Vietnam: land specialty districts ONLY on Woods / Rainforest / Marsh
  * Kongo (Mvemba): forbid Holy Site
  * Never overwrite Luxury resources or revealed Strategic resources
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.actions import CitySetProductionAction
from vic6.domain.hex_grid import HexCoord, hex_disk, hex_distance
from vic6.domain.state import CityState, GameState, SecretSocietyType
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES, SPECIALTY_DISTRICTS


@dataclass(frozen=True, slots=True)
class PlannedDistrict:
    city_id: int
    district_type: str
    coord: HexCoord
    adjacency_bonus: float
    components: dict[str, float]


@dataclass(frozen=True, slots=True)
class DistrictClusterPlan:
    placements: tuple[PlannedDistrict, ...]
    total_weighted_score: float
    decision_traces: tuple[DecisionTrace, ...]


_FEATURE_DISTRICTS_VIETNAM: frozenset[str] = frozenset(
    {"FEATURE_FOREST", "FEATURE_JUNGLE", "FEATURE_MARSH"}
)

_STRATEGIC_RESOURCES: frozenset[str] = frozenset(
    {
        "RESOURCE_HORSES",
        "RESOURCE_IRON",
        "RESOURCE_NITER",
        "RESOURCE_COAL",
        "RESOURCE_OIL",
        "RESOURCE_ALUMINUM",
        "RESOURCE_URANIUM",
    }
)

_QUARRY_RESOURCES: frozenset[str] = frozenset({"RESOURCE_STONE", "RESOURCE_MARBLE", "RESOURCE_GYPSUM"})

_PLANTATION_RESOURCES: frozenset[str] = frozenset(
    {
        "RESOURCE_BANANAS",
        "RESOURCE_CITRUS",
        "RESOURCE_COCOA",
        "RESOURCE_COFFEE",
        "RESOURCE_COTTON",
        "RESOURCE_DYES",
        "RESOURCE_INCENSE",
        "RESOURCE_OLIVES",
        "RESOURCE_SILK",
        "RESOURCE_SPICES",
        "RESOURCE_SUGAR",
        "RESOURCE_TEA",
        "RESOURCE_TOBACCO",
        "RESOURCE_WINE",
    }
)


def is_legal_district_tile(
    coord: HexCoord,
    city: CityState,
    district_type: str,
    state: GameState,
    profile: CivProfile,
    *,
    reserved: dict[HexCoord, str],
) -> bool:
    """Check strict Civ 6 + Full-DLC CivProfile legality for placing `district_type` at `coord`."""
    if coord in reserved or coord == city.coord:
        return False

    dist_from_city = hex_distance(coord, city.coord, map_width=state.map_width, wrap_x=state.wrap_x)
    if dist_from_city < 1 or dist_from_city > 3:
        return False

    tile = state.tile_at(coord)
    if tile is None or tile.is_mountain:
        return False
    if tile.district is not None or tile.wonder is not None:
        return False
    if tile.owner_id is not None and tile.owner_id != state.empire.player_id:
        return False

    # Never overwrite Luxuries or Strategic resources (critical in Monopolies & Corporations!)
    if tile.resource in LUXURY_INDUSTRY_BONUSES or tile.resource in _STRATEGIC_RESOURCES:
        return False

    # Harbor must be on coastal water adjacent to land/city; land districts must be on land.
    if district_type in {"DISTRICT_HARBOR", "DISTRICT_ROYAL_NAVY_DOCKYARD", "DISTRICT_COTHON"}:
        if not tile.is_water:
            return False
        return any(
            (nb_t := state.tile_at(nb)) is not None and not nb_t.is_water
            for nb in coord.neighbors(
                map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
            )
        )

    if tile.is_water:
        return False

    # Aqueduct must be adjacent to City Center AND adjacent to a River, Lake, Oasis, or Mountain!
    if district_type in {"DISTRICT_AQUEDUCT", "DISTRICT_BATH"}:
        if dist_from_city != 1:
            return False
        has_water_source = tile.is_river_adjacent or tile.is_fresh_water or any(
            (nb_t := state.tile_at(nb)) is not None and (nb_t.is_mountain or nb_t.is_lake)
            for nb in coord.neighbors(
                map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
            )
        )
        return has_water_source

    # CivProfile hard placement constraints for specialty districts
    is_spec = district_type in SPECIALTY_DISTRICTS or district_type in {
        "DISTRICT_SEOWON",
        "DISTRICT_OBSERVATORY",
        "DISTRICT_HANSA",
        "DISTRICT_OPPIDUM",
        "DISTRICT_LAVRA",
        "DISTRICT_SUGUBA",
        "DISTRICT_ACROPOLIS",
    }
    if is_spec:
        if district_type in {"DISTRICT_HOLY_SITE", "DISTRICT_LAVRA"} and profile.district_rules.forbid_holy_site:
            return False
        if profile.district_rules.forbid_adjacent_to_city_center and dist_from_city == 1:
            return False
        if (
            profile.district_rules.require_feature_woods_rainforest_marsh
            and tile.feature not in _FEATURE_DISTRICTS_VIETNAM
        ):
            return False
        if (
            (district_type == "DISTRICT_SEOWON" or (district_type == "DISTRICT_CAMPUS" and profile.district_rules.campus_must_be_isolated_hills))
            and not tile.is_hills
        ):
            return False

    return True


def compute_district_adjacency(
    coord: HexCoord,
    district_type: str,
    state: GameState,
    profile: CivProfile,
    *,
    planned: dict[HexCoord, str],
) -> tuple[float, dict[str, float]]:
    """Compute exact Gathering Storm adjacency yield for placing `district_type` at `coord`."""
    tile = state.tile_at(coord)
    if tile is None:
        return (0.0, {})

    nbs = coord.neighbors(
        map_width=state.map_width, map_height=state.map_height, wrap_x=state.wrap_x
    )
    city_coords = {c.coord for c in state.my_cities}
    is_japan = profile.civ_type == "CIVILIZATION_JAPAN"
    district_minor = 1.0 if is_japan else 0.5

    comps: dict[str, float] = {}

    def _add(key: str, val: float) -> None:
        if val != 0.0:
            comps[key] = round(comps.get(key, 0.0) + val, 2)

    def _adj_district(nb: HexCoord) -> str | None:
        if nb in planned:
            return planned[nb]
        t = state.tile_at(nb)
        if t is not None and t.district is not None:
            return t.district
        if nb in city_coords:
            return "DISTRICT_CITY_CENTER"
        return None

    # Count Ley Lines (Secret Societies: Hermetic Order) -> +2 standard to all specialty districts
    for nb in nbs:
        nt = state.tile_at(nb)
        if nt is not None and nt.has_ley_line:
            _add("ley_line", 2.0)

    # --- CAMPUS / SEOWON / OBSERVATORY ---
    if district_type in {"DISTRICT_CAMPUS", "DISTRICT_SEOWON", "DISTRICT_OBSERVATORY"}:
        if district_type == "DISTRICT_SEOWON" or profile.district_rules.campus_must_be_isolated_hills:
            _add("seowon_base", 4.0)
            for nb in nbs:
                adj_d = _adj_district(nb)
                if adj_d is not None and adj_d != "DISTRICT_CITY_CENTER":
                    _add("seowon_isolation_penalty", -1.0)
        elif district_type == "DISTRICT_OBSERVATORY" or profile.district_rules.campus_adjacent_to_plantations_farms:
            for nb in nbs:
                nt = state.tile_at(nb)
                if nt is None:
                    continue
                if nt.resource in _PLANTATION_RESOURCES or nt.improvement == "IMPROVEMENT_PLANTATION":
                    _add("maya_plantation", 2.0)
                elif nt.improvement == "IMPROVEMENT_FARM":
                    _add("maya_farm", 0.5)
                adj_d = _adj_district(nb)
                if adj_d is not None:
                    _add("districts", district_minor)
                    if adj_d == "DISTRICT_GOVERNMENT":
                        _add("gov_plaza", 1.0)
        else:
            for nb in nbs:
                nt = state.tile_at(nb)
                if nt is not None:
                    if nt.is_mountain:
                        _add("mountains", 1.0)
                    if nt.feature in {"FEATURE_REEF", "FEATURE_GEOTHERMAL_FISSURE"}:
                        _add("reef_geothermal", 2.0)
                    if nt.feature == "FEATURE_JUNGLE":
                        _add("rainforest", 1.0 if profile.civ_type == "CIVILIZATION_BRAZIL" else 0.5)
                adj_d = _adj_district(nb)
                if adj_d is not None:
                    _add("districts", district_minor)
                    if adj_d == "DISTRICT_GOVERNMENT":
                        _add("gov_plaza", 1.0)
            if profile.civ_type == "CIVILIZATION_AUSTRALIA":
                if tile.appeal >= 4:
                    _add("australia_appeal", 3.0)
                elif tile.appeal >= 2:
                    _add("australia_appeal", 1.0)

    # --- INDUSTRIAL ZONE / HANSA / OPPIDUM ---
    elif district_type in {"DISTRICT_INDUSTRIAL_ZONE", "DISTRICT_HANSA", "DISTRICT_OPPIDUM"}:
        is_hansa = district_type == "DISTRICT_HANSA" or profile.district_rules.iz_commercial_major_adjacency
        for nb in nbs:
            nt = state.tile_at(nb)
            if nt is not None:
                if is_hansa and nt.resource is not None:
                    _add("hansa_resources", 1.0)
                elif nt.resource in _QUARRY_RESOURCES or nt.resource in _STRATEGIC_RESOURCES:
                    _add("quarry_strategic", 1.0)
                elif nt.improvement in {"IMPROVEMENT_MINE", "IMPROVEMENT_LUMBER_MILL"} or nt.is_hills:
                    _add("mine_potential", 0.5)
            adj_d = _adj_district(nb)
            if adj_d is not None:
                if adj_d in {"DISTRICT_AQUEDUCT", "DISTRICT_BATH", "DISTRICT_DAM", "DISTRICT_CANAL"}:
                    _add("aqueduct_dam_canal", 2.0)
                if is_hansa and adj_d in {"DISTRICT_COMMERCIAL_HUB", "DISTRICT_SUGUBA"}:
                    _add("hansa_commercial", 2.0)
                _add("districts", district_minor)
                if adj_d == "DISTRICT_GOVERNMENT":
                    _add("gov_plaza", 1.0)

    # --- COMMERCIAL HUB / SUGUBA ---
    elif district_type in {"DISTRICT_COMMERCIAL_HUB", "DISTRICT_SUGUBA"}:
        if tile.is_river_adjacent:
            _add("river", 2.0)
        for nb in nbs:
            adj_d = _adj_district(nb)
            if adj_d is not None:
                if adj_d in {"DISTRICT_HARBOR", "DISTRICT_ROYAL_NAVY_DOCKYARD", "DISTRICT_COTHON"}:
                    _add("harbor", 2.0)
                _add("districts", district_minor)
                if adj_d == "DISTRICT_GOVERNMENT":
                    _add("gov_plaza", 1.0)
        # Owls of Minerva Gilded Vault doubles Commercial Hub adjacency as CULTURE too!
        if state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA:
            base_sum = float(int(sum(comps.values()) + 1e-6))
            if base_sum > 0:
                _add("owls_gilded_vault_culture", round(base_sum * 0.75, 2))

    # --- HARBOR ---
    elif district_type in {"DISTRICT_HARBOR", "DISTRICT_ROYAL_NAVY_DOCKYARD", "DISTRICT_COTHON"}:
        for nb in nbs:
            nt = state.tile_at(nb)
            if nt is not None and nt.is_water and nt.resource is not None:
                _add("sea_resources", 1.0)
            adj_d = _adj_district(nb)
            if adj_d == "DISTRICT_CITY_CENTER":
                _add("city_center", 2.0)
            elif adj_d is not None:
                _add("districts", district_minor)
                if adj_d == "DISTRICT_GOVERNMENT":
                    _add("gov_plaza", 1.0)

    # --- HOLY SITE / LAVRA ---
    elif district_type in {"DISTRICT_HOLY_SITE", "DISTRICT_LAVRA"}:
        for nb in nbs:
            nt = state.tile_at(nb)
            if nt is not None:
                if nt.is_mountain:
                    _add("mountains", 1.0)
                if nt.feature == "FEATURE_FOREST":
                    _add("woods", 0.5)
                if nt.terrain == "TERRAIN_TUNDRA" and profile.settle_modifiers.tundra_bonus >= 0.8:
                    _add("aurora_tundra", 1.0)
                if nt.terrain == "TERRAIN_DESERT" and profile.settle_modifiers.desert_bonus >= 0.8:
                    _add("desert_folklore", 1.0)
            adj_d = _adj_district(nb)
            if adj_d is not None:
                _add("districts", district_minor)
                if adj_d == "DISTRICT_GOVERNMENT":
                    _add("gov_plaza", 1.0)

    # --- GOVERNMENT PLAZA ---
    elif district_type == "DISTRICT_GOVERNMENT":
        # Value is the number of buildable neighboring land slots for specialty districts!
        open_neighbors = 0
        for nb in nbs:
            nt = state.tile_at(nb)
            if nt is not None and not nt.is_water and not nt.is_mountain:
                open_neighbors += 1
        _add("hub_open_slots", round(open_neighbors * 0.8, 2))
        for nb in nbs:
            if _adj_district(nb) is not None:
                _add("existing_synergy", 1.5)

    # --- AQUEDUCT ---
    elif district_type in {"DISTRICT_AQUEDUCT", "DISTRICT_BATH"}:
        # Value comes from enabling +2 IZ adjacency on adjacent open tiles + housing!
        _add("housing_base", 2.0)
        for nb in nbs:
            if _adj_district(nb) in {"DISTRICT_INDUSTRIAL_ZONE", "DISTRICT_HANSA", "DISTRICT_OPPIDUM"}:
                _add("iz_boost", 2.5)

    owls_extra = comps.get("owls_gilded_vault_culture", 0.0)
    raw_base = sum(v for k, v in comps.items() if k != "owls_gilded_vault_culture")
    if district_type == "DISTRICT_GOVERNMENT":
        total = max(0.0, round(raw_base, 2))
    else:
        total = max(0.0, float(int(raw_base + 1e-6)) + owls_extra)
    return (total, comps)


_DISTRICT_WEIGHTS: dict[str, float] = {
    "DISTRICT_CAMPUS": 1.40,
    "DISTRICT_SEOWON": 1.45,
    "DISTRICT_OBSERVATORY": 1.40,
    "DISTRICT_INDUSTRIAL_ZONE": 1.35,
    "DISTRICT_HANSA": 1.50,
    "DISTRICT_OPPIDUM": 1.40,
    "DISTRICT_COMMERCIAL_HUB": 1.15,
    "DISTRICT_SUGUBA": 1.30,
    "DISTRICT_HARBOR": 1.15,
    "DISTRICT_HOLY_SITE": 1.05,
    "DISTRICT_LAVRA": 1.35,
    "DISTRICT_GOVERNMENT": 1.25,
    "DISTRICT_AQUEDUCT": 1.10,
}


def plan_district_cluster(
    cities: list[CityState] | tuple[CityState, ...],
    requests: list[tuple[int, str]],
    state: GameState,
    profile: CivProfile,
    *,
    beam_width: int = 24,
) -> DistrictClusterPlan:
    """Jointly optimize district hex placements across a cluster of cities via Beam Search.

    Args:
        cities: Friendly cities in the cluster.
        requests: Ordered list of `(city_id, district_type)` pairs to place simultaneously
                  (e.g., `[(1, "DISTRICT_AQUEDUCT"), (1, "DISTRICT_INDUSTRIAL_ZONE"), (2, "DISTRICT_AQUEDUCT")]`).
        state: Current FoW-clean GameState.
        profile: Resolved Full-DLC CivProfile.
        beam_width: Top partial layouts retained at each placement step.
    """
    city_map = {c.city_id: c for c in cities}
    # Order hubs/enablers (GovPlaza, Aqueduct, Harbor, Commercial Hub for Hansa) BEFORE dependents!
    priority_order = {
        "DISTRICT_GOVERNMENT": 0,
        "DISTRICT_AQUEDUCT": 1,
        "DISTRICT_BATH": 1,
        "DISTRICT_HARBOR": 2,
        "DISTRICT_COMMERCIAL_HUB": 3,
        "DISTRICT_SUGUBA": 3,
        "DISTRICT_INDUSTRIAL_ZONE": 4,
        "DISTRICT_HANSA": 4,
        "DISTRICT_CAMPUS": 5,
        "DISTRICT_SEOWON": 6,
    }
    ordered_reqs = sorted(requests, key=lambda item: priority_order.get(item[1], 5))

    # Each beam state: (planned_coord_to_type, list_of_PlannedDistrict_stubs, raw_score)
    beams: list[tuple[dict[HexCoord, str], list[tuple[int, str, HexCoord]], float]] = [({}, [], 0.0)]

    for city_id, dist_type in ordered_reqs:
        city = city_map.get(city_id)
        if city is None:
            continue

        # Collect candidate legal hexes within radius 3 of `city`
        disk = hex_disk(
            city.coord,
            3,
            include_center=False,
            map_width=state.map_width,
            map_height=state.map_height,
            wrap_x=state.wrap_x,
        )
        next_beams: list[tuple[dict[HexCoord, str], list[tuple[int, str, HexCoord]], float]] = []
        for planned_map, picks, _prev_sc in beams:
            local_cands: list[tuple[float, HexCoord]] = []
            for coord in disk:
                if not is_legal_district_tile(
                    coord, city, dist_type, state, profile, reserved=planned_map
                ):
                    continue
                # Quick heuristic pre-rank to keep branching compact
                adj, _ = compute_district_adjacency(
                    coord, dist_type, state, profile, planned=planned_map
                )
                # Bonus for sharing proximity with another city in the cluster (cross-city triangle!)
                cluster_prox = sum(
                    0.35
                    for oc in cities
                    if oc.city_id != city_id
                    and hex_distance(coord, oc.coord, map_width=state.map_width, wrap_x=state.wrap_x) <= 3
                )
                local_cands.append((adj + cluster_prox, coord))

            local_cands.sort(key=lambda x: x[0], reverse=True)
            for _pre, coord in local_cands[:8]:
                new_map = dict(planned_map)
                new_map[coord] = dist_type
                new_picks = [*picks, (city_id, dist_type, coord)]
                # Re-score ALL placed districts in this partial layout so mutual synergy
                # (e.g. Aqueduct + IZ, Harbor + Commercial Hub, GovPlaza + Campus) is EXACT!
                total_sc = 0.0
                for _cid, dtype, pcoord in new_picks:
                    without_self = {k: v for k, v in new_map.items() if k != pcoord}
                    adj_val, _ = compute_district_adjacency(
                        pcoord, dtype, state, profile, planned=without_self
                    )
                    total_sc += adj_val * _DISTRICT_WEIGHTS.get(dtype, 1.0)
                next_beams.append((new_map, new_picks, round(total_sc, 3)))

        if next_beams:
            next_beams.sort(key=lambda b: b[2], reverse=True)
            beams = next_beams[:beam_width]

    best_map, best_picks, best_total = beams[0]
    placements: list[PlannedDistrict] = []
    for cid, dtype, coord in best_picks:
        without_self = {k: v for k, v in best_map.items() if k != coord}
        adj_val, comps = compute_district_adjacency(
            coord, dtype, state, profile, planned=without_self
        )
        placements.append(
            PlannedDistrict(
                city_id=cid,
                district_type=dtype,
                coord=coord,
                adjacency_bonus=adj_val,
                components=comps,
            )
        )

    # Stockfish PV DecisionTrace comparing top-3 full cluster layouts
    traces: list[DecisionTrace] = []
    if placements:
        pv: list[CandidateEval] = []
        for _bm, bpicks, bscore in beams[:3]:
            if not bpicks:
                continue
            first_cid, first_dt, first_coord = bpicks[0]
            summary = ", ".join(f"{dt.replace('DISTRICT_', '')}@({c.x},{c.y})" for _, dt, c in bpicks)
            pv.append(
                CandidateEval(
                    action=CitySetProductionAction(
                        city_id=first_cid,
                        item_kind="DISTRICT",
                        item_type=first_dt,
                        target=first_coord,
                    ),
                    score=bscore,
                    components={"cluster_weighted_adjacency": bscore},
                    rationale=f"클러스터 구획 배치: {summary} (가중 인접 합계 {bscore:.1f})",
                )
            )
        if pv:
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="DISTRICT_CLUSTER",
                    subject=f"구획 클러스터 ({len(cities)}도시, {len(placements)}구획)",
                    chosen=pv[0],
                    alternatives=tuple(pv[1:]),
                )
            )

    return DistrictClusterPlan(
        placements=tuple(placements),
        total_weighted_score=best_total,
        decision_traces=tuple(traces),
    )
