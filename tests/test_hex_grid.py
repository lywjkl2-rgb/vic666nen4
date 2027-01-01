"""Tests for exact Civilization VI odd-r Y-up cylindrical hex grid geometry."""

from __future__ import annotations

import itertools

from vic6.domain.hex_grid import Direction, HexCoord, hex_disk, hex_distance, hex_line, hex_ring


def test_cube_roundtrip_all_parities() -> None:
    for y in range(0, 12):
        for x in range(0, 12):
            c = HexCoord(x=x, y=y)
            q, r, s = c.to_cube()
            assert q + r + s == 0
            assert HexCoord.from_cube(q, r) == c


def test_even_and_odd_row_neighbors_exact() -> None:
    # Even row (y=2): NE=(2,3), E=(3,2), SE=(2,1), SW=(1,1), W=(1,2), NW=(1,3)
    even = HexCoord(x=2, y=2)
    assert even.step(Direction.NORTHEAST) == HexCoord(x=2, y=3)
    assert even.step(Direction.EAST) == HexCoord(x=3, y=2)
    assert even.step(Direction.SOUTHEAST) == HexCoord(x=2, y=1)
    assert even.step(Direction.SOUTHWEST) == HexCoord(x=1, y=1)
    assert even.step(Direction.WEST) == HexCoord(x=1, y=2)
    assert even.step(Direction.NORTHWEST) == HexCoord(x=1, y=3)

    # Odd row (y=3): shifted +0.5 East -> NE=(3,4), E=(3,3), SE=(3,2), SW=(2,2), W=(1,3), NW=(2,4)
    odd = HexCoord(x=2, y=3)
    assert odd.step(Direction.NORTHEAST) == HexCoord(x=3, y=4)
    assert odd.step(Direction.EAST) == HexCoord(x=3, y=3)
    assert odd.step(Direction.SOUTHEAST) == HexCoord(x=3, y=2)
    assert odd.step(Direction.SOUTHWEST) == HexCoord(x=2, y=2)
    assert odd.step(Direction.WEST) == HexCoord(x=1, y=3)
    assert odd.step(Direction.NORTHWEST) == HexCoord(x=2, y=4)


def test_neighbor_symmetry_and_unit_distance() -> None:
    for y in range(2, 8):
        for x in range(2, 8):
            a = HexCoord(x=x, y=y)
            nbs = a.neighbors(map_width=20, map_height=20)
            assert len(nbs) == 6
            for b in nbs:
                assert hex_distance(a, b, map_width=20) == 1
                assert a in b.neighbors(map_width=20, map_height=20)


def test_cylindrical_x_wrap_distance_and_step() -> None:
    width, height = 84, 54
    left_edge = HexCoord(x=0, y=10)
    right_edge = HexCoord(x=83, y=10)
    assert left_edge.step(Direction.WEST, map_width=width, map_height=height) == right_edge
    assert hex_distance(left_edge, right_edge, map_width=width, wrap_x=True) == 1
    assert hex_distance(left_edge, right_edge, map_width=width, wrap_x=False) == 83


def test_ring_and_disk_counts_and_hex_line() -> None:
    center = HexCoord(x=10, y=10)
    assert len(hex_ring(center, 1, map_width=30, map_height=30)) == 6
    assert len(hex_ring(center, 2, map_width=30, map_height=30)) == 12
    assert len(hex_ring(center, 3, map_width=30, map_height=30)) == 18
    assert len(hex_disk(center, 2, map_width=30, map_height=30)) == 1 + 6 + 12

    target = HexCoord(x=14, y=12)
    line = list(hex_line(center, target, map_width=30, map_height=30))
    assert line[0] == center
    assert line[-1] == target
    for a, b in itertools.pairwise(line):
        assert hex_distance(a, b, map_width=30) == 1
