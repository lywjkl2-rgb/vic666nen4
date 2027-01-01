"""Security & fairness tests: prove zero Fog-of-War leakage in real Lua 5.1 + Python guard."""

from __future__ import annotations

import pytest

from vic6.bridge.fow_guard import FogOfWarViolationError, validate_fow_integrity
from vic6.domain.hex_grid import HexCoord
from vic6.domain.state import (
    CityState,
    EmpirePrivateState,
    GameState,
    PlayerPublicState,
    SecretSocietyType,
    TileState,
    TileVisibility,
    UnitState,
)
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6LuaSource,
    FakeCiv6World,
    FakeLuxuryStatus,
    FakePlayer,
    FakePlot,
    FakeUnit,
)


def test_real_lua51_snapshot_blocks_all_planted_fow_secrets() -> None:
    """Execute production snapshot_query.lua inside Lua 5.1 and verify ZERO hidden leaks."""
    world = FakeCiv6World(
        turn=33,
        width=10,
        height=8,
        players={
            0: FakePlayer(
                player_id=0,
                civ_type="CIVILIZATION_JAPAN",
                leader_type="LEADER_TOKUGAWA",
                gold=145.0,
                science_yield=18.5,
                culture_yield=14.0,
                joined_society=SecretSocietyType.OWLS_OF_MINERVA.value,
                discovered_societies=[SecretSocietyType.OWLS_OF_MINERVA.value],
                society_level=1,
                luxury_monopolies=[
                    FakeLuxuryStatus("RESOURCE_MERCURY", 2, 2, 3, has_industry=True)
                ],
            ),
            1: FakePlayer(
                player_id=1,
                civ_type="CIVILIZATION_ROME",
                leader_type="LEADER_TRAJAN",
                met_by_local=True,
                military_strength=150,
                science_yield=28.0,
                joined_society=SecretSocietyType.SANGUINE_PACT.value,
            ),
            # PLANTED SECRET #1: Unmet rival with unique canary tokens
            2: FakePlayer(
                player_id=2,
                civ_type="CIVILIZATION_SECRET_CANARY_CIV",
                leader_type="LEADER_SECRET_CANARY",
                met_by_local=False,
                military_strength=999,
                science_yield=777.0,
                joined_society=SecretSocietyType.VOIDSINGERS.value,
            ),
        },
        plots={
            (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", owner=0),
            (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", resource="RESOURCE_MERCURY", improvement="IMPROVEMENT_INDUSTRY", owner=0),
            (4, 2): FakePlot(4, 2, TileVisibility.REVEALED, "TERRAIN_PLAINS", owner=1),
            # PLANTED SECRET #2: Unrevealed plot with canary resource
            (8, 6): FakePlot(8, 6, TileVisibility.UNREVEALED, "TERRAIN_TUNDRA", resource="RESOURCE_SECRET_DIAMOND", owner=2),
        },
        cities=[
            FakeCity(1, 0, "Kyoto", 2, 2, is_capital=True, population=5),
            # Legitimate revealed foreign city
            FakeCity(2, 1, "Rome", 4, 2, is_capital=True, population=6),
            # PLANTED SECRET #3: Hidden foreign city on UNREVEALED plot
            FakeCity(3, 2, "SECRET_CANARY_CITY", 8, 6, is_capital=True, population=12),
        ],
        units=[
            FakeUnit(10, 0, "UNIT_WARRIOR", 2, 2, hp=100, combat=20),
            # Legitimate visible enemy unit on VISIBLE tile
            FakeUnit(20, 1, "UNIT_LEGION", 3, 2, hp=90, combat=40),
            # PLANTED SECRET #4: Enemy unit standing in REVEALED fog (NOT VISIBLE!)
            FakeUnit(21, 1, "UNIT_FOG_CANARY_SPEARMAN", 4, 2, hp=100, combat=25),
            # PLANTED SECRET #5: Enemy unit standing on UNREVEALED tile
            FakeUnit(22, 2, "UNIT_UNREVEALED_CANARY_TANK", 8, 6, hp=100, combat=85),
        ],
    )

    source = FakeCiv6LuaSource(world)
    state = source.capture_state()

    # Check raw Lua wire string itself contains ZERO planted secret canary strings!
    raw = source.last_raw_output
    for secret in (
        "CIVILIZATION_SECRET_CANARY_CIV",
        "LEADER_SECRET_CANARY",
        "RESOURCE_SECRET_DIAMOND",
        "SECRET_CANARY_CITY",
        "UNIT_FOG_CANARY_SPEARMAN",
        "UNIT_UNREVEALED_CANARY_TANK",
    ):
        assert secret not in raw, f"FoW LEAK in Lua wire output: {secret}"

    # Verify legitimate data WAS preserved accurately!
    assert state.turn == 33
    assert state.empire.leader_type == "LEADER_TOKUGAWA"
    assert state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA
    assert state.empire.monopolies.luxuries["RESOURCE_MERCURY"].has_industry
    assert state.empire.monopolies.luxuries["RESOURCE_MERCURY"].is_monopoly  # 2/3 = 66.7% >= 60%
    assert (8, 6) not in state.tiles
    assert len(state.tiles) == 3
    assert [c.name for c in state.revealed_foreign_cities] == ["Rome"]
    assert [u.unit_type for u in state.visible_enemy_units] == ["UNIT_LEGION"]
    assert [p.leader_type for p in state.met_major_rivals] == ["LEADER_TRAJAN"]


def test_python_fow_guard_rejects_every_leak_vector() -> None:
    base_empire = EmpirePrivateState(player_id=0)

    # Vector 1: UNREVEALED tile present
    s1 = GameState(
        turn=10,
        empire=base_empire,
        tiles={(1, 1): TileState(coord=HexCoord(x=1, y=1), visibility=TileVisibility.UNREVEALED)},
    )
    with pytest.raises(FogOfWarViolationError, match="UNREVEALED"):
        validate_fow_integrity(s1)

    # Vector 2: Enemy unit on REVEALED (fogged) tile instead of VISIBLE
    s2 = GameState(
        turn=10,
        empire=base_empire,
        tiles={(4, 4): TileState(coord=HexCoord(x=4, y=4), visibility=TileVisibility.REVEALED)},
        visible_enemy_units=(
            UnitState(unit_id=9, owner_id=1, unit_type="UNIT_WARRIOR", coord=HexCoord(x=4, y=4)),
        ),
    )
    with pytest.raises(FogOfWarViolationError, match="leaked on REVEALED"):
        validate_fow_integrity(s2)

    # Vector 3: Foreign city without revealed tile
    s3 = GameState(
        turn=10,
        empire=base_empire,
        revealed_foreign_cities=(
            CityState(city_id=9, owner_id=1, name="Hidden", coord=HexCoord(x=7, y=7)),
        ),
    )
    with pytest.raises(FogOfWarViolationError, match="Foreign city"):
        validate_fow_integrity(s3)

    # Vector 4: Unmet major player leaking stats
    s4 = GameState(
        turn=10,
        empire=base_empire,
        players=(
            PlayerPublicState(
                player_id=2,
                civ_type="CIVILIZATION_RUSSIA",
                leader_type="LEADER_PETER_GREAT",
                is_met=False,
                science_per_turn=55.0,
            ),
        ),
    )
    with pytest.raises(FogOfWarViolationError, match="Unmet player"):
        validate_fow_integrity(s4)
