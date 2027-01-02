"""Deterministic parser from sentinel-framed Lua wire output to GameState."""

from __future__ import annotations

from vic6.bridge.fow_guard import validate_fow_integrity
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameModesConfig,
    GameState,
    LuxuryMonopolyStatus,
    MonopolyCorporationState,
    PlayerPublicState,
    SecretSocietyState,
    SecretSocietyType,
    TechCivicItemProgress,
    TileState,
    TileVisibility,
    UnitState,
)
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES


class WireParseError(ValueError):
    """Raised when Lua snapshot output is truncated or malformed."""


def _parse_society(raw: str) -> SecretSocietyType | None:
    if not raw:
        return None
    try:
        return SecretSocietyType(raw)
    except ValueError:
        return None


def parse_snapshot_wire(
    raw_output: str,
    *,
    base_tiles: dict[tuple[int, int], TileState] | None = None,
) -> GameState:
    """Parse `__VIC6_BEGIN__ ... __VIC6_END__` wire text into a FoW-verified GameState.

    When the Lua snapshot emits `DELTA|1` and `base_tiles` is provided, unchanged tiles are
    preserved from `base_tiles` and only modified / newly-revealed `TILE` records are overlaid.
    """
    lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
    try:
        start_idx = lines.index("__VIC6_BEGIN__")
        end_idx = lines.index("__VIC6_END__", start_idx + 1)
    except ValueError as exc:
        raise WireParseError("Missing __VIC6_BEGIN__ / __VIC6_END__ framing sentinels") from exc

    turn = 1
    map_width = 84
    map_height = 54
    wrap_x = True
    wrap_y = False
    local_id = 0
    civ_type = "CIVILIZATION_ROME"
    leader_type = "LEADER_TRAJAN"
    ss_enabled = True
    mc_enabled = True
    game_speed = "GAMESPEED_STANDARD"

    treasury_gold = 0.0
    gold_per_turn = 0.0
    faith = 0.0
    faith_per_turn = 0.0
    science_per_turn = 0.0
    culture_per_turn = 0.0
    diplomatic_favor = 0
    trade_routes_used = 0
    trade_routes_cap = 0
    governor_titles_unspent = 0
    envoys_unspent = 0
    can_change_policies_free = False
    current_era = "ERA_ANCIENT"
    era_score = 0
    era_dark_threshold = 12
    era_golden_threshold = 24
    turns_until_era_end: int | None = None
    current_tech: str | None = None
    current_civic: str | None = None
    current_government = "GOVERNMENT_CHIEFDOM"
    active_policies: list[str] = []
    unlocked_policies: list[str] = []
    techs: dict[str, TechCivicItemProgress] = {}
    civics: dict[str, TechCivicItemProgress] = {}

    ss_joined: SecretSocietyType | None = None
    ss_level = 0
    ss_discovered: list[SecretSocietyType] = []
    luxuries: dict[str, LuxuryMonopolyStatus] = {}
    players: list[PlayerPublicState] = []
    my_cities: list[CityState] = []
    foreign_cities: list[CityState] = []
    my_units: list[UnitState] = []
    enemy_units: list[UnitState] = []
    tiles: dict[tuple[int, int], TileState] = {}

    meta_seen = False
    for line in lines[start_idx + 1 : end_idx]:
        parts = line.split("|")
        tag = parts[0]

        if tag == "DELTA" and len(parts) >= 2:
            tiles = dict(base_tiles) if parts[1] == "1" and base_tiles is not None else {}

        elif tag == "META":
            meta_seen = True
            turn = int(parts[1])
            map_width = int(parts[2])
            map_height = int(parts[3])
            wrap_x = parts[4] == "1"
            wrap_y = parts[5] == "1"
            local_id = int(parts[6])
            civ_type = parts[7]
            leader_type = parts[8]
            ss_enabled = parts[9] == "1"
            mc_enabled = parts[10] == "1"
            if len(parts) > 11 and parts[11]:
                game_speed = parts[11]

        elif tag == "EMPIRE":
            treasury_gold = float(parts[1])
            gold_per_turn = float(parts[2])
            faith = float(parts[3])
            faith_per_turn = float(parts[4])
            science_per_turn = float(parts[5])
            culture_per_turn = float(parts[6])
            diplomatic_favor = int(float(parts[7]))
            trade_routes_used = int(parts[8])
            trade_routes_cap = int(parts[9])
            governor_titles_unspent = int(parts[10])
            can_change_policies_free = parts[11] == "1"
            current_tech = parts[12] or None
            current_civic = parts[13] or None
            if len(parts) > 14 and parts[14]:
                envoys_unspent = int(float(parts[14]))

        elif tag == "ERA" and len(parts) >= 5:
            current_era = parts[1] or "ERA_ANCIENT"
            era_score = int(float(parts[2]))
            era_dark_threshold = int(float(parts[3]))
            era_golden_threshold = int(float(parts[4]))
            if len(parts) > 5 and parts[5]:
                cd = int(float(parts[5]))
                turns_until_era_end = cd if cd >= 0 else None

        elif tag == "GOV" and len(parts) > 1 and parts[1]:
            current_government = parts[1]

        elif tag == "POL_ACTIVE" and len(parts) > 1 and parts[1]:
            active_policies = [p.strip() for p in parts[1].split(",") if p.strip()]

        elif tag == "POL_UNLOCKED" and len(parts) > 1 and parts[1]:
            unlocked_policies = [p.strip() for p in parts[1].split(",") if p.strip()]

        elif tag == "TECH" and len(parts) >= 7:
            t_name = parts[1]
            techs[t_name] = TechCivicItemProgress(
                item_type=t_name,
                completed=parts[2] == "1",
                can_research=parts[3] == "1",
                boosted=parts[4] == "1",
                progress=float(parts[5]),
                cost=max(1.0, float(parts[6])),
            )

        elif tag == "CIVIC" and len(parts) >= 7:
            c_name = parts[1]
            civics[c_name] = TechCivicItemProgress(
                item_type=c_name,
                completed=parts[2] == "1",
                can_research=parts[3] == "1",
                boosted=parts[4] == "1",
                progress=float(parts[5]),
                cost=max(1.0, float(parts[6])),
            )

        elif tag == "SS":
            ss_joined = _parse_society(parts[1])
            ss_level = int(parts[2])
            if len(parts) > 3 and parts[3]:
                for token in parts[3].split(","):
                    parsed = _parse_society(token.strip())
                    if parsed is not None:
                        ss_discovered.append(parsed)

        elif tag == "LUX":
            res_type = parts[1]
            bonus_info = LUXURY_INDUSTRY_BONUSES.get(res_type)
            luxuries[res_type] = LuxuryMonopolyStatus(
                resource_type=res_type,
                owned_improved=int(parts[2]),
                owned_total=int(parts[3]),
                world_total_known=int(parts[4]),
                has_industry=parts[5] == "1",
                has_corporation=parts[6] == "1",
                products_created=int(parts[7]),
                industry_bonus_category=bonus_info.category if bonus_info else "UNKNOWN",
            )

        elif tag == "PLAYER":
            is_major_flag = (parts[14] == "1") if len(parts) > 14 and parts[14] else True
            is_cs_flag = (parts[15] == "1") if len(parts) > 15 and parts[15] else False
            ob_to_us = (parts[16] == "1") if len(parts) > 16 and parts[16] else False
            ob_from_us = (parts[17] == "1") if len(parts) > 17 and parts[17] else False
            players.append(
                PlayerPublicState(
                    player_id=int(parts[1]),
                    civ_type=parts[2],
                    leader_type=parts[3],
                    is_major=is_major_flag,
                    is_city_state=is_cs_flag,
                    is_met=parts[4] == "1",
                    military_strength=int(float(parts[5])),
                    science_per_turn=float(parts[6]),
                    culture_per_turn=float(parts[7]),
                    faith_per_turn=float(parts[8]),
                    cities_count=int(parts[9]),
                    at_war=parts[10] == "1",
                    is_friend=parts[11] == "1",
                    delegation_sent=parts[12] == "1",
                    open_borders_to_us=ob_to_us,
                    open_borders_from_us=ob_from_us,
                    secret_society=_parse_society(parts[13]) if len(parts) > 13 else None,
                )
            )

        elif tag == "TILE":
            x, y = int(parts[1]), int(parts[2])
            vis = TileVisibility(parts[3])
            owner_raw = int(parts[14])
            imp = parts[12] or None
            tiles[(x, y)] = TileState(
                coord=HexCoord(x=x, y=y),
                visibility=vis,
                terrain=parts[4],
                feature=parts[5] or None,
                is_hills=parts[6] == "1",
                is_mountain=parts[7] == "1",
                is_water=parts[8] == "1",
                is_fresh_water=parts[9] == "1",
                is_river_adjacent=parts[10] == "1",
                resource=parts[11] or None,
                improvement=imp,
                district=parts[13] or None,
                owner_id=owner_raw if owner_raw >= 0 else None,
                has_industry=(imp == "IMPROVEMENT_INDUSTRY"),
                has_corporation=(imp == "IMPROVEMENT_CORPORATION"),
            )

        elif tag == "CITY":
            cid = int(parts[1])
            owner = int(parts[2])
            c_districts = (
                tuple(d.strip() for d in parts[15].split(",") if d.strip())
                if len(parts) > 15 and parts[15]
                else ()
            )
            c_buildings = (
                tuple(b.strip() for b in parts[16].split(",") if b.strip())
                if len(parts) > 16 and parts[16]
                else ()
            )
            cx = int(parts[4])
            cy = int(parts[5])
            if cx < 0 or cy < 0:
                continue
            city = CityState(
                city_id=cid,
                owner_id=owner,
                name=parts[3],
                coord=HexCoord(x=cx, y=cy),
                is_capital=parts[6] == "1",
                population=max(1, int(parts[7])),
                current_production=parts[8] or None,
                production_progress=max(0.0, float(parts[9])),
                production_cost=max(0.0, float(parts[10])),
                amenities=int(float(parts[11])),
                amenities_needed=int(float(parts[12])),
                loyalty=float(parts[13]),
                loyalty_per_turn=float(parts[14]),
                districts=c_districts,
                buildings=c_buildings,
            )
            if owner == local_id:
                my_cities.append(city)
            else:
                foreign_cities.append(city)

        elif tag == "UNIT":
            uid = int(parts[1])
            owner = int(parts[2])
            ux = int(parts[4])
            uy = int(parts[5])
            if ux < 0 or uy < 0:
                continue
            u = UnitState(
                unit_id=uid,
                owner_id=owner,
                unit_type=parts[3],
                coord=HexCoord(x=ux, y=uy),
                hp=max(0, min(100, int(float(parts[6])))),
                combat_strength=max(0, int(float(parts[7]))),
                ranged_strength=max(0, int(float(parts[8]))),
                moves_remaining=max(0.0, float(parts[9])),
                max_moves=max(0.0, float(parts[10])),
                build_charges=max(0, int(parts[11])),
                is_civilian=parts[12] == "1",
            )
            if owner == local_id:
                my_units.append(u)
            else:
                enemy_units.append(u)

    if not meta_seen:
        raise WireParseError("Missing META record in snapshot output")

    empire = EmpirePrivateState(
        player_id=local_id,
        civ_type=civ_type,
        leader_type=leader_type,
        treasury_gold=treasury_gold,
        gold_per_turn=gold_per_turn,
        faith=faith,
        faith_per_turn=faith_per_turn,
        science_per_turn=science_per_turn,
        culture_per_turn=culture_per_turn,
        diplomatic_favor=diplomatic_favor,
        trade_routes_used=trade_routes_used,
        trade_routes_cap=trade_routes_cap,
        governor_titles_unspent=governor_titles_unspent,
        envoys_unspent=envoys_unspent,
        can_change_policies_free=can_change_policies_free,
        era_score=era_score,
        era_dark_threshold=era_dark_threshold,
        era_golden_threshold=era_golden_threshold,
        turns_until_era_end=turns_until_era_end,
        current_government=current_government,
        active_policies=tuple(active_policies),
        unlocked_policies=tuple(unlocked_policies),
        current_tech=current_tech,
        current_civic=current_civic,
        techs=techs,
        civics=civics,
        secret_societies=SecretSocietyState(
            enabled=ss_enabled,
            discovered=tuple(ss_discovered),
            joined=ss_joined,
            promotion_level=ss_level,
        ),
        monopolies=MonopolyCorporationState(
            enabled=mc_enabled,
            luxuries=luxuries,
        ),
    )

    state = GameState(
        turn=turn,
        game_speed=game_speed,
        current_era=current_era,
        map_width=map_width,
        map_height=map_height,
        wrap_x=wrap_x,
        wrap_y=wrap_y,
        modes=GameModesConfig(
            secret_societies=ss_enabled,
            monopolies_and_corporations=mc_enabled,
        ),
        empire=empire,
        my_cities=tuple(my_cities),
        my_units=tuple(my_units),
        visible_enemy_units=tuple(enemy_units),
        revealed_foreign_cities=tuple(foreign_cities),
        players=tuple(players),
        tiles=tiles,
    )

    # Secondary defense-in-depth FoW verification.
    validate_fow_integrity(state)
    return state
