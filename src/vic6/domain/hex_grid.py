"""Exact Civilization VI hex grid geometry (odd-r offset, Y-up, cylindrical X-wrap).

Civilization VI uses pointy-top hexes with:
- Origin (0, 0) at bottom-left.
- X increasing East (rightward), Y increasing North (upward).
- Odd rows (y % 2 == 1) shifted +0.5 hex East relative to even rows.
- DirectionTypes order in Civ 6 Lua:
  0 = NE, 1 = E, 2 = SE, 3 = SW, 4 = W, 5 = NW.
"""

from __future__ import annotations

from collections.abc import Iterator
from enum import IntEnum

from pydantic import BaseModel, ConfigDict


class Direction(IntEnum):
    """Exact Civilization VI DirectionTypes enum values."""

    NORTHEAST = 0
    EAST = 1
    SOUTHEAST = 2
    SOUTHWEST = 3
    WEST = 4
    NORTHWEST = 5


# (dx, dy) offsets for pointy-top odd-r with Y increasing North (upward).
_EVEN_ROW_OFFSETS: tuple[tuple[int, int], ...] = (
    (0, 1),   # NE
    (1, 0),   # E
    (0, -1),  # SE
    (-1, -1), # SW
    (-1, 0),  # W
    (-1, 1),  # NW
)

_ODD_ROW_OFFSETS: tuple[tuple[int, int], ...] = (
    (1, 1),   # NE
    (1, 0),   # E
    (1, -1),  # SE
    (0, -1),  # SW
    (-1, 0),  # W
    (0, 1),   # NW
)


class HexCoord(BaseModel):
    """Immutable Civilization VI plot coordinate (x, y)."""

    model_config = ConfigDict(frozen=True)

    x: int
    y: int

    def to_cube(self) -> tuple[int, int, int]:
        """Convert Civ 6 odd-r offset (x, y) to axial/cube (q, r, s) with q + r + s = 0."""
        q = self.x - (self.y - (self.y & 1)) // 2
        r = self.y
        s = -q - r
        return (q, r, s)

    @classmethod
    def from_cube(cls, q: int, r: int) -> HexCoord:
        """Convert axial/cube (q, r) back to Civ 6 odd-r offset (x, y)."""
        x = q + (r - (r & 1)) // 2
        return cls(x=x, y=r)

    def normalize(
        self,
        map_width: int,
        map_height: int,
        wrap_x: bool = True,
        wrap_y: bool = False,
    ) -> HexCoord | None:
        """Wrap or bounds-check coordinate against map dimensions."""
        nx = self.x % map_width if wrap_x else self.x
        ny = self.y % map_height if wrap_y else self.y
        if not (0 <= nx < map_width and 0 <= ny < map_height):
            return None
        return HexCoord(x=nx, y=ny)

    def step(
        self,
        direction: Direction,
        map_width: int | None = None,
        map_height: int | None = None,
        wrap_x: bool = True,
        wrap_y: bool = False,
    ) -> HexCoord | None:
        """Return adjacent coordinate in the given Civ 6 Direction."""
        offsets = _ODD_ROW_OFFSETS if (self.y & 1) else _EVEN_ROW_OFFSETS
        dx, dy = offsets[int(direction)]
        nxt = HexCoord(x=self.x + dx, y=self.y + dy)
        if map_width is not None and map_height is not None:
            return nxt.normalize(map_width, map_height, wrap_x=wrap_x, wrap_y=wrap_y)
        return nxt

    def neighbors(
        self,
        map_width: int | None = None,
        map_height: int | None = None,
        wrap_x: bool = True,
        wrap_y: bool = False,
    ) -> list[HexCoord]:
        """Return valid adjacent hexes in Civ 6 Direction order (NE, E, SE, SW, W, NW)."""
        result: list[HexCoord] = []
        for d in Direction:
            nb = self.step(
                d,
                map_width=map_width,
                map_height=map_height,
                wrap_x=wrap_x,
                wrap_y=wrap_y,
            )
            if nb is not None:
                result.append(nb)
        return result


def _cube_distance(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> int:
    return (abs(c1[0] - c2[0]) + abs(c1[1] - c2[1]) + abs(c1[2] - c2[2])) // 2


def hex_distance(
    a: HexCoord,
    b: HexCoord,
    map_width: int | None = None,
    wrap_x: bool = True,
) -> int:
    """Compute exact Civ 6 hex distance, accounting for cylindrical X wrapping."""
    ca = a.to_cube()
    cb = b.to_cube()
    best = _cube_distance(ca, cb)
    if wrap_x and map_width is not None and map_width > 0:
        for shift in (-map_width, map_width):
            shifted = HexCoord(x=b.x + shift, y=b.y).to_cube()
            d = _cube_distance(ca, shifted)
            if d < best:
                best = d
    return best


def hex_disk(
    center: HexCoord,
    radius: int,
    *,
    include_center: bool = True,
    map_width: int | None = None,
    map_height: int | None = None,
    wrap_x: bool = True,
) -> list[HexCoord]:
    """Return all hexes within distance <= radius of center."""
    if radius < 0:
        return []
    cq, cr, _ = center.to_cube()
    seen: set[HexCoord] = set()
    out: list[HexCoord] = []
    for dq in range(-radius, radius + 1):
        r_min = max(-radius, -dq - radius)
        r_max = min(radius, -dq + radius)
        for dr in range(r_min, r_max + 1):
            if not include_center and dq == 0 and dr == 0:
                continue
            raw = HexCoord.from_cube(cq + dq, cr + dr)
            coord = (
                raw.normalize(map_width, map_height, wrap_x=wrap_x)
                if map_width is not None and map_height is not None
                else raw
            )
            if coord is not None and coord not in seen:
                seen.add(coord)
                out.append(coord)
    return out


def hex_ring(
    center: HexCoord,
    radius: int,
    *,
    map_width: int | None = None,
    map_height: int | None = None,
    wrap_x: bool = True,
) -> list[HexCoord]:
    """Return all hexes at exact distance == radius from center."""
    if radius == 0:
        return [center]
    if radius < 0:
        return []
    return [
        h
        for h in hex_disk(
            center,
            radius,
            include_center=False,
            map_width=map_width,
            map_height=map_height,
            wrap_x=wrap_x,
        )
        if hex_distance(center, h, map_width=map_width, wrap_x=wrap_x) == radius
    ]


def _cube_round(qf: float, rf: float, sf: float) -> tuple[int, int, int]:
    q = round(qf)
    r = round(rf)
    s = round(sf)
    q_diff = abs(q - qf)
    r_diff = abs(r - rf)
    s_diff = abs(s - sf)
    if q_diff > r_diff and q_diff > s_diff:
        q = -r - s
    elif r_diff > s_diff:
        r = -q - s
    else:
        s = -q - r
    return (q, r, s)


def hex_line(
    a: HexCoord,
    b: HexCoord,
    map_width: int | None = None,
    map_height: int | None = None,
    wrap_x: bool = True,
) -> Iterator[HexCoord]:
    """Yield hexes along the line from a to b (inclusive) for ranged Line-of-Sight checks."""
    # Choose shortest cylindrical shift for b if wrap_x is enabled.
    target = b
    if wrap_x and map_width is not None and map_width > 0:
        ca = a.to_cube()
        candidates = [
            HexCoord(x=b.x, y=b.y),
            HexCoord(x=b.x - map_width, y=b.y),
            HexCoord(x=b.x + map_width, y=b.y),
        ]
        target = min(candidates, key=lambda c: _cube_distance(ca, c.to_cube()))

    q1, r1, s1 = a.to_cube()
    q2, r2, s2 = target.to_cube()
    n = _cube_distance((q1, r1, s1), (q2, r2, s2))
    if n == 0:
        yield a
        return

    # Small deterministic nudge prevents tie ambiguity on exact hex edges.
    eps_q, eps_r, eps_s = 1e-6, 2e-6, -3e-6
    for i in range(n + 1):
        t = i / n
        qf = q1 + eps_q + (q2 - q1) * t
        rf = r1 + eps_r + (r2 - r1) * t
        sf = s1 + eps_s + (s2 - s1) * t
        rq, rr, _ = _cube_round(qf, rf, sf)
        raw = HexCoord.from_cube(rq, rr)
        if map_width is not None and map_height is not None:
            norm = raw.normalize(map_width, map_height, wrap_x=wrap_x)
            if norm is not None:
                yield norm
        else:
            yield raw
