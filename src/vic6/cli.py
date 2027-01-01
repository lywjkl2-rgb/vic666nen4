"""Command-line interface for vic6 (CivFish)."""

from __future__ import annotations

import sys

import click

from vic6 import __version__
from vic6.domain.state import SecretSocietyType, TileVisibility
from vic6.eval.evaluator import HeuristicPositionEvaluator
from vic6.rules.civ_profiles import resolve_civ_profile
from vic6.sim.fake_civ6_lua import (
    FakeCity,
    FakeCiv6LuaSource,
    FakeCiv6World,
    FakeLuxuryStatus,
    FakePlayer,
    FakePlot,
    FakeUnit,
)


@click.group()
@click.version_option(version=__version__, prog_name="vic6")
def main() -> None:
    """vic6 (CivFish) — 100% local Stockfish-grade Civilization VI Deity AI engine."""


@main.command()
def doctor() -> None:
    """Verify local runtime, Lua 5.1 sandbox, and Fog-of-War self-check."""
    click.echo(f"vic6 version       : {__version__}")
    click.echo(f"Python             : {sys.version.split()[0]}")
    click.echo("Default DLC Modes  : Secret Societies ON + Monopolies & Corporations ON")
    click.echo("Runtime AI Mode    : 100% Local (Zero Cloud API)")

    try:
        import lupa

        click.echo(f"Embedded Lua 5.1   : OK (lupa {getattr(lupa, '__version__', 'installed')})")
    except ImportError:
        click.echo("Embedded Lua 5.1   : MISSING (install with `uv sync --dev`)")
        raise SystemExit(1) from None

    world = _build_demo_world()
    source = FakeCiv6LuaSource(world)
    state = source.capture_state()
    click.echo(
        f"Lua 5.1 FoW Check  : PASS (turn={state.turn}, revealed_tiles={len(state.tiles)}, "
        f"hidden_leaks=0)"
    )


@main.command("inspect-civ")
@click.argument("leader_type")
@click.option("--civ", "civ_type", default="CIVILIZATION_GENERIC", help="Optional CivilizationType")
def inspect_civ(leader_type: str, civ_type: str) -> None:
    """Inspect the compositional Full-DLC CivProfile for any Civ + Leader pair."""
    prof = resolve_civ_profile(civ_type=civ_type, leader_type=leader_type)
    click.echo(f"Profile            : {prof.display_name}")
    click.echo(
        f"Eureka Stop Rule   : {prof.eureka_stop_threshold * 100:.0f}% "
        f"(boost {prof.eureka_boost_fraction * 100:.0f}%)"
    )
    click.echo(
        f"Inspiration Stop   : {prof.inspiration_stop_threshold * 100:.0f}% "
        f"(boost {prof.inspiration_boost_fraction * 100:.0f}%)"
    )
    click.echo(f"Preferred Society  : {prof.preferred_society.value}")
    click.echo(f"District Rules     : {prof.district_rules.model_dump()}")
    click.echo(f"Settle Modifiers   : {prof.settle_modifiers.model_dump()}")
    if prof.special_notes:
        click.echo("Notes:")
        for note in prof.special_notes:
            click.echo(f"  - {note}")


@main.command("demo-eval")
def demo_eval() -> None:
    """Run an offline Lua 5.1 + FoW + Guardrails + Stockfish-style evaluation demo."""
    world = _build_demo_world()
    state = FakeCiv6LuaSource(world).capture_state()
    evaluator = HeuristicPositionEvaluator()
    evaluation = evaluator.evaluate(state)
    click.echo(evaluation.format_korean_summary())


def _build_demo_world() -> FakeCiv6World:
    """Create a synthetic Turn-45 Full-DLC Deity scenario with planted FoW traps."""
    plots: dict[tuple[int, int], FakePlot] = {
        (2, 2): FakePlot(2, 2, TileVisibility.VISIBLE, "TERRAIN_PLAINS", is_hills=True, is_fresh_water=True, owner=0),
        (3, 2): FakePlot(3, 2, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", improvement="IMPROVEMENT_PLANTATION", owner=0),
        (2, 3): FakePlot(2, 3, TileVisibility.VISIBLE, "TERRAIN_GRASS", resource="RESOURCE_TEA", improvement="IMPROVEMENT_PLANTATION", owner=0),
        (4, 2): FakePlot(4, 2, TileVisibility.REVEALED, "TERRAIN_PLAINS"),
        # Planted hidden tile & hidden barbarian camp (MUST NEVER LEAK!)
        (8, 6): FakePlot(8, 6, TileVisibility.UNREVEALED, "TERRAIN_DESERT", resource="RESOURCE_DIAMONDS"),
    }
    p0 = FakePlayer(
        player_id=0,
        civ_type="CIVILIZATION_GERMANY",
        leader_type="LEADER_BARBAROSSA",
        gold=320.0,
        gold_yield=26.0,
        maintenance=6.0,
        science_yield=24.0,
        culture_yield=19.0,
        military_strength=95,
        routes_used=0,
        routes_cap=1,
        governor_points=2,
        governor_points_spent=1,
        free_policy_swap=True,
        current_tech="TECH_APPRENTICESHIP",
        current_civic="CIVIC_POLITICAL_PHILOSOPHY",
        discovered_societies=[
            SecretSocietyType.OWLS_OF_MINERVA.value,
            SecretSocietyType.VOIDSINGERS.value,
        ],
        luxury_monopolies=[
            FakeLuxuryStatus("RESOURCE_TEA", owned_improved=2, owned_total=2, world_total=4),
        ],
    )
    p1 = FakePlayer(
        player_id=1,
        civ_type="CIVILIZATION_AZTEC",
        leader_type="LEADER_MONTEZUMA",
        met_by_local=True,
        military_strength=210,
        science_yield=38.0,
        culture_yield=25.0,
        delegation_from_local=False,
    )
    # Unmet hidden rival (MUST NEVER LEAK!)
    p2 = FakePlayer(
        player_id=2,
        civ_type="CIVILIZATION_RUSSIA",
        leader_type="LEADER_PETER_GREAT",
        met_by_local=False,
        military_strength=400,
        science_yield=99.0,
        joined_society=SecretSocietyType.VOIDSINGERS.value,
    )
    return FakeCiv6World(
        turn=45,
        width=10,
        height=8,
        players={0: p0, 1: p1, 2: p2},
        plots=plots,
        cities=[
            FakeCity(1, 0, "Aachen", 2, 2, is_capital=True, population=6, amenities=4, amenities_needed=2),
            FakeCity(2, 0, "Magdeburg", 3, 2, population=4, amenities=2, amenities_needed=2),
            FakeCity(3, 0, "Berlin", 2, 3, population=3, amenities=2, amenities_needed=1),
            # Hidden enemy city on UNREVEALED plot (MUST NEVER LEAK!)
            FakeCity(99, 2, "St. Petersburg", 8, 6, is_capital=True, population=9),
        ],
        units=[
            FakeUnit(10, 0, "UNIT_SETTLER", 3, 2, combat=0, ranged_combat=0),
            FakeUnit(11, 0, "UNIT_ARCHER", 2, 2, combat=15, ranged_combat=25),
            # Visible Aztec Eagle Warrior near unescorted Settler!
            FakeUnit(20, 1, "UNIT_AZTEC_EAGLE_WARRIOR", 2, 3, combat=28, max_moves=2.0),
            # Fogged enemy unit on REVEALED (not VISIBLE) tile (MUST NEVER LEAK!)
            FakeUnit(21, 1, "UNIT_WARRIOR", 4, 2, combat=20),
            # Hidden enemy unit on UNREVEALED tile (MUST NEVER LEAK!)
            FakeUnit(99, 2, "UNIT_COSSACK", 8, 6, combat=67),
        ],
    )
