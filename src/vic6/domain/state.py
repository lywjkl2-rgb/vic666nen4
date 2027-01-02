"""Immutable domain state models for Civilization VI (Gathering Storm Full DLC).

Includes first-class support for:
- Strict Fog-of-War visibility states (REVEALED vs VISIBLE; UNREVEALED never enters state).
- Secret Societies mode (discovered societies, chosen society, promotion rank, rival society tags).
- Monopolies & Corporations mode (industries, corporations, products, luxury share & tourism boost).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from vic6.domain.hex_grid import HexCoord


class TileVisibility(StrEnum):
    """Visibility level of a map plot from Player 0's perspective."""

    UNREVEALED = "UNREVEALED"  # Must never be present in a FoW-clean GameState
    REVEALED = "REVEALED"      # Explored fog (static terrain/borders only; no live enemy units)
    VISIBLE = "VISIBLE"        # Active sight (live unit positions visible)


class VictoryPath(StrEnum):
    """Strategic victory path targets."""

    SCIENCE = "SCIENCE"
    DOMINATION = "DOMINATION"
    CULTURE = "CULTURE"
    DIPLOMACY = "DIPLOMACY"
    RELIGION = "RELIGION"


class SecretSocietyType(StrEnum):
    """The four Secret Societies in Civilization VI."""

    OWLS_OF_MINERVA = "SECRETSOCIETY_OWLS_OF_MINERVA"
    VOIDSINGERS = "SECRETSOCIETY_VOIDSINGERS"
    HERMETIC_ORDER = "SECRETSOCIETY_HERMETIC_ORDER"
    SANGUINE_PACT = "SECRETSOCIETY_SANGUINE_PACT"


class GamePhase(StrEnum):
    """Macro game phase for dynamic strategy & scoring weights."""

    SURVIVAL = "SURVIVAL"        # T1-T50: Capital, survival, barbarians, early defense
    EXPANSION = "EXPANSION"      # T50-T105: City count snowball, core districts, Feudalism
    SNOWBALL = "SNOWBALL"        # T105-T170: Tier-2/3 buildings, corps/monopolies, Kilwa/pivots
    FINISHER = "FINISHER"        # T170+: Spaceport rush / conquest finish / culture surge


class YieldVector(BaseModel):
    """Six core Civilization VI yields."""

    model_config = ConfigDict(frozen=True)

    food: float = 0.0
    production: float = 0.0
    gold: float = 0.0
    science: float = 0.0
    culture: float = 0.0
    faith: float = 0.0

    def __add__(self, other: YieldVector) -> YieldVector:
        return YieldVector(
            food=self.food + other.food,
            production=self.production + other.production,
            gold=self.gold + other.gold,
            science=self.science + other.science,
            culture=self.culture + other.culture,
            faith=self.faith + other.faith,
        )

    def total(self) -> float:
        return self.food + self.production + self.gold + self.science + self.culture + self.faith


class TileState(BaseModel):
    """Single revealed or visible hex plot."""

    model_config = ConfigDict(frozen=True)

    coord: HexCoord
    visibility: TileVisibility
    terrain: str = "TERRAIN_GRASS"
    feature: str | None = None
    is_hills: bool = False
    is_mountain: bool = False
    is_water: bool = False
    is_lake: bool = False
    is_coastal_land: bool = False
    is_fresh_water: bool = False
    is_river_adjacent: bool = False
    river_edges: tuple[int, ...] = ()
    resource: str | None = None
    resource_class: str | None = None  # RESOURCECLASS_BONUS / LUXURY / STRATEGIC / ARTIFACT
    improvement: str | None = None
    is_pillaged: bool = False
    district: str | None = None
    wonder: str | None = None
    owner_id: int | None = None
    city_id: int | None = None
    appeal: int = 0
    defense_modifier: int = 0
    yields: YieldVector = Field(default_factory=YieldVector)
    has_goody_hut: bool = False
    has_barbarian_camp: bool = False
    has_ley_line: bool = False
    has_industry: bool = False
    has_corporation: bool = False


class UnitState(BaseModel):
    """Friendly or currently-visible enemy unit."""

    model_config = ConfigDict(frozen=True)

    unit_id: int
    owner_id: int
    unit_type: str
    unit_class: str = "PROMOTION_CLASS_MELEE"
    coord: HexCoord
    hp: int = 100
    max_hp: int = 100
    combat_strength: int = 20
    ranged_strength: int = 0
    bombard_strength: int = 0
    attack_range: int = 0
    moves_remaining: float = 2.0
    max_moves: float = 2.0
    build_charges: int = 0
    spread_charges: int = 0
    promotions: tuple[str, ...] = ()
    can_promote: bool = False
    fortified_turns: int = 0
    is_embarked: bool = False
    is_civilian: bool = False
    is_religious: bool = False
    has_attacked: bool = False
    is_vampire: bool = False


class CityState(BaseModel):
    """Friendly or revealed/visible foreign city."""

    model_config = ConfigDict(frozen=True)

    city_id: int
    owner_id: int
    name: str
    coord: HexCoord
    is_capital: bool = False
    population: int = 1
    hp: int = 200
    max_hp: int = 200
    wall_hp: int = 0
    max_wall_hp: int = 0
    defense_strength: int = 15
    is_besieged: bool = False
    food_surplus: float = 0.0
    housing: float = 2.0
    amenities: int = 0
    amenities_needed: int = 0
    loyalty: float = 100.0
    loyalty_per_turn: float = 20.0
    yields: YieldVector = Field(default_factory=YieldVector)
    current_production: str | None = None
    production_progress: float = 0.0
    production_cost: float = 0.0
    districts: tuple[str, ...] = ()
    buildings: tuple[str, ...] = ()
    product_slots_total: int = 0
    product_slots_filled: int = 0
    governor_type: str | None = None
    governor_established: bool = False
    can_ranged_strike: bool = False

    @property
    def net_amenities(self) -> int:
        return self.amenities - self.amenities_needed


class VictoryProgressSnapshot(BaseModel):
    """Observable victory progress for any met major civilization."""

    model_config = ConfigDict(frozen=True)

    science_stage: int = 0            # 0=none, 1=satellite, 2=moon, 3=mars, 4=exoplanet, 5=won
    exoplanet_lightyears: float = 0.0
    exoplanet_needed: float = 50.0
    exoplanet_speed: float = 1.0
    dom_capitals_held: int = 1
    dom_capitals_needed: int = 8
    culture_visiting_tourists: int = 0
    culture_domestic_tourists: int = 1
    culture_needed_tourists: int = 100
    tourism_per_turn: float = 0.0
    monopoly_tourism_modifier_pct: float = 0.0
    religion_civs_converted: int = 0
    religion_civs_total: int = 8
    diplo_points: int = 0
    diplo_needed: int = 20


class PlayerPublicState(BaseModel):
    """Publicly visible state of a met civilization or city-state."""

    model_config = ConfigDict(frozen=True)

    player_id: int
    civ_type: str
    leader_type: str
    is_major: bool = True
    is_city_state: bool = False
    is_barbarian: bool = False
    is_alive: bool = True
    is_met: bool = False
    score: int = 0
    military_strength: int = 0
    science_per_turn: float = 0.0
    culture_per_turn: float = 0.0
    faith_per_turn: float = 0.0
    gold: float = 0.0
    gold_per_turn: float = 0.0
    diplomatic_favor: int = 0
    techs_researched: int = 0
    civics_completed: int = 0
    cities_count: int = 0
    era: str = "ERA_ANCIENT"
    relationship_score: int = 0
    at_war: bool = False
    is_friend: bool = False
    is_ally: bool = False
    delegation_sent: bool = False
    open_borders_to_us: bool = False
    open_borders_from_us: bool = False
    secret_society: SecretSocietyType | None = None
    victory_progress: VictoryProgressSnapshot = Field(default_factory=VictoryProgressSnapshot)


class LuxuryMonopolyStatus(BaseModel):
    """Tracks a single luxury resource under Monopolies & Corporations mode."""

    model_config = ConfigDict(frozen=True)

    resource_type: str
    owned_improved: int = 0
    owned_total: int = 0
    world_total_known: int = 0
    has_industry: bool = False
    has_corporation: bool = False
    products_created: int = 0
    industry_bonus_category: str = "UNKNOWN"

    @property
    def share_ratio(self) -> float:
        if self.world_total_known <= 0:
            return 0.0
        return self.owned_improved / self.world_total_known

    @property
    def is_monopoly(self) -> bool:
        return self.world_total_known > 0 and self.share_ratio >= 0.60


class SecretSocietyState(BaseModel):
    """Player 0 Secret Societies mode state."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    discovered: tuple[SecretSocietyType, ...] = ()
    joined: SecretSocietyType | None = None
    promotion_level: int = 0  # 0..4


class MonopolyCorporationState(BaseModel):
    """Player 0 Monopolies & Corporations mode state."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    luxuries: dict[str, LuxuryMonopolyStatus] = Field(default_factory=dict)
    great_merchants_available: int = 0
    total_monopoly_tourism_pct: float = 0.0


class DistrictDiscountTracker(BaseModel):
    """Exact counts required for Civ 6's hidden 40% district discount mechanic.

    Formula:
      A = unlocked_specialty_types
      B = completed_specialty_total
      C_t = placed_or_completed_by_type[t]
      Discount applies to district type t iff (B >= A) and (C_t < B / A).
    """

    model_config = ConfigDict(frozen=True)

    unlocked_specialty_types: int = 0
    completed_specialty_total: int = 0
    placed_or_completed_by_type: dict[str, int] = Field(default_factory=dict)


class TechCivicItemProgress(BaseModel):
    """Progress and boost state for a tech or civic."""

    model_config = ConfigDict(frozen=True)

    item_type: str
    cost: float
    progress: float = 0.0
    boosted: bool = False
    completed: bool = False
    can_research: bool = True

    @property
    def progress_ratio(self) -> float:
        if self.cost <= 0:
            return 1.0 if self.completed else 0.0
        return min(1.0, self.progress / self.cost)


class EmpirePrivateState(BaseModel):
    """Full private state of Player 0 (the local engine)."""

    model_config = ConfigDict(frozen=True)

    player_id: int = 0
    civ_type: str = "CIVILIZATION_ROME"
    leader_type: str = "LEADER_TRAJAN"
    treasury_gold: float = 0.0
    gold_per_turn: float = 0.0
    faith: float = 0.0
    faith_per_turn: float = 0.0
    science_per_turn: float = 0.0
    culture_per_turn: float = 0.0
    diplomatic_favor: int = 0
    strategic_resources: dict[str, int] = Field(default_factory=dict)
    luxury_counts: dict[str, int] = Field(default_factory=dict)
    current_tech: str | None = None
    current_civic: str | None = None
    techs: dict[str, TechCivicItemProgress] = Field(default_factory=dict)
    civics: dict[str, TechCivicItemProgress] = Field(default_factory=dict)
    active_policies: tuple[str, ...] = ()
    unlocked_policies: tuple[str, ...] = ()
    current_government: str = "GOVERNMENT_CHIEFDOM"
    can_change_policies_free: bool = False
    trade_routes_used: int = 0
    trade_routes_cap: int = 0
    era_score: int = 0
    era_dark_threshold: int = 12
    era_golden_threshold: int = 24
    turns_until_era_end: int | None = None
    governor_titles_unspent: int = 0
    envoys_unspent: int = 0
    pending_blockers: tuple[str, ...] = ()
    district_discount: DistrictDiscountTracker = Field(default_factory=DistrictDiscountTracker)
    secret_societies: SecretSocietyState = Field(default_factory=SecretSocietyState)
    monopolies: MonopolyCorporationState = Field(default_factory=MonopolyCorporationState)


class GameModesConfig(BaseModel):
    """Active Civilization VI game modes (Secret Societies + Monopolies default ON)."""

    model_config = ConfigDict(frozen=True)

    secret_societies: bool = True
    monopolies_and_corporations: bool = True
    heroes_and_legends: bool = False
    barbarian_clans: bool = False
    dramatic_ages: bool = False
    apocalypse: bool = False
    zombies: bool = False
    tech_civic_shuffle: bool = False


class GameState(BaseModel):
    """Complete, strictly Fog-of-War-compliant snapshot of a single Civ 6 turn."""

    model_config = ConfigDict(frozen=True)

    turn: int
    game_speed: str = "GAMESPEED_STANDARD"
    difficulty: str = "DIFFICULTY_DEITY"
    ruleset: str = "RULESET_EXPANSION_2"
    modes: GameModesConfig = Field(default_factory=GameModesConfig)
    map_width: int = 84
    map_height: int = 54
    wrap_x: bool = True
    wrap_y: bool = False
    current_era: str = "ERA_ANCIENT"
    empire: EmpirePrivateState
    my_cities: tuple[CityState, ...] = ()
    my_units: tuple[UnitState, ...] = ()
    visible_enemy_units: tuple[UnitState, ...] = ()
    revealed_foreign_cities: tuple[CityState, ...] = ()
    players: tuple[PlayerPublicState, ...] = ()
    tiles: dict[tuple[int, int], TileState] = Field(default_factory=dict)

    def tile_at(self, coord: HexCoord) -> TileState | None:
        return self.tiles.get((coord.x, coord.y))

    @property
    def speed_turn_scale(self) -> float:
        """Multiplier mapping current game-speed turn to Standard-speed (500-turn) equivalent."""
        scales = {
            "GAMESPEED_ONLINE": 2.0,
            "GAMESPEED_QUICK": 1.5,
            "GAMESPEED_STANDARD": 1.0,
            "GAMESPEED_EPIC": 2.0 / 3.0,
            "GAMESPEED_MARATHON": 1.0 / 3.0,
        }
        return scales.get(self.game_speed.upper(), 1.0)

    @property
    def standard_turn(self) -> int:
        """Turn number normalized to Standard-speed (500-turn) pace (e.g. Online T100 -> 200)."""
        return max(1, round(self.turn * self.speed_turn_scale))

    @property
    def my_military_strength(self) -> int:
        for p in self.players:
            if p.player_id == self.empire.player_id:
                return p.military_strength
        return sum(u.combat_strength for u in self.my_units if not u.is_civilian)

    @property
    def met_major_rivals(self) -> list[PlayerPublicState]:
        return [
            p
            for p in self.players
            if p.is_major and p.is_alive and p.is_met and p.player_id != self.empire.player_id
        ]
