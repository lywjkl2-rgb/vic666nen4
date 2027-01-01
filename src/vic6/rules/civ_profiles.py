"""Declarative compositional Civilization + Leader trait engine (Full DLC Random Leader ready).

Instead of brittle per-leader if/else scripts, every engine module reads a resolved
`CivProfile` composed from:
  1. Universal Gathering Storm baseline
  2. Civilization-level mechanics (unique districts, placement rules, eureka rates, terrain bias)
  3. Leader-level overrides (alternate leaders/personas like Bull Moose vs Rough Rider Teddy,
     Qin Mandate vs Unifier, Victoria Empire vs Steam, Kublai China vs Mongolia, Yongle, etc.)

Any unseen or modded Civ/Leader cleanly resolves to a strong universal Deity baseline
and can be further enriched from live Civ 6 `GameInfo` in Phase 1.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from vic6.domain.state import SecretSocietyType, VictoryPath


class DistrictPlacementRules(BaseModel):
    """Special civ/leader district placement constraints & overrides."""

    model_config = ConfigDict(frozen=True)

    forbid_adjacent_to_city_center: bool = False          # Gaul (Ambiorix)
    require_feature_woods_rainforest_marsh: bool = False  # Vietnam (Lady Trieu)
    forbid_holy_site: bool = False                        # Kongo (Mvemba a Nzinga)
    campus_must_be_isolated_hills: bool = False           # Korea (Seowon)
    campus_adjacent_to_plantations_farms: bool = False    # Maya (Observatory)
    iz_commercial_major_adjacency: bool = False           # Germany (Hansa)
    unique_specialty_district: str | None = None


class SettleScoringModifiers(BaseModel):
    """Terrain & geometry modifiers used by the City Settle Planner."""

    model_config = ConfigDict(frozen=True)

    starts_in_ocean: bool = False           # Maori (Kupe)
    forbid_bonus_harvest: bool = False      # Maori (Kupe)
    no_fresh_water_housing: bool = False    # Maya (Lady Six Sky)
    capital_six_tile_bonus: bool = False    # Maya (+10% <=6, -15% >6)
    tundra_bonus: float = 0.0               # Russia, Canada
    desert_bonus: float = 0.0               # Mali, Nubia, Australia
    rainforest_bonus: float = 0.0           # Brazil, Vietnam
    coastal_priority: float = 0.0           # Portugal, Phoenicia, Indonesia, Norway, England
    appeal_priority: float = 0.0            # Bull Moose Teddy, Australia, Brazil, Maori
    mountain_priority: float = 0.0          # Inca


class CivProfile(BaseModel):
    """Resolved compositional gameplay profile for any (civ_type, leader_type) pair."""

    model_config = ConfigDict(frozen=True)

    civ_type: str
    leader_type: str
    display_name: str
    eureka_boost_fraction: float = 0.40     # 0.50 China, 1.00 Babylon (Hammurabi)
    inspiration_boost_fraction: float = 0.40
    science_rate_multiplier: float = 1.0    # 0.50 Babylon
    gold_buy_bias: float = 0.0              # >0 for Mali, Portugal
    faith_engine_bias: float = 0.0          # >0 for Russia, Khmer, Ethiopia, Theodora, Saladin
    early_war_threat_bias: float = 0.0      # >0 for Aztec, Nubia, Sumeria, Gaul, Macedon, Zulu
    turn1_auto_friend: bool = False         # Gilgamesh (accepts T1 friendship!)
    coastal_only_intl_trade: bool = False   # Portugal (Joao III)
    has_lijia_projects: bool = False        # Yongle (China)
    district_rules: DistrictPlacementRules = Field(default_factory=DistrictPlacementRules)
    settle_modifiers: SettleScoringModifiers = Field(default_factory=SettleScoringModifiers)
    preferred_society: SecretSocietyType = SecretSocietyType.OWLS_OF_MINERVA
    victory_priors: dict[VictoryPath, float] = Field(
        default_factory=lambda: {
            VictoryPath.SCIENCE: 0.50,
            VictoryPath.DOMINATION: 0.20,
            VictoryPath.CULTURE: 0.15,
            VictoryPath.DIPLOMACY: 0.10,
            VictoryPath.RELIGION: 0.05,
        }
    )
    special_notes: tuple[str, ...] = ()

    @property
    def eureka_stop_threshold(self) -> float:
        """Progress ratio at which research should pause when a Eureka is achievable."""
        return max(0.0, round(1.0 - self.eureka_boost_fraction, 4))

    @property
    def inspiration_stop_threshold(self) -> float:
        """Progress ratio at which civic research should pause when an Inspiration is achievable."""
        return max(0.0, round(1.0 - self.inspiration_boost_fraction, 4))


# --- Civilization-level overrides (mechanics shared across alternate leaders) ---
_CIV_OVERRIDES: dict[str, dict[str, object]] = {
    "CIVILIZATION_BABYLON_STK": {
        "eureka_boost_fraction": 1.00,
        "science_rate_multiplier": 0.50,
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": (
            "바빌론: 유레카 100% 즉시 해금 / 턴 과학 -50%. 일반 연구 대신 유레카 체인 최우선!",
        ),
    },
    "CIVILIZATION_CHINA": {
        "eureka_boost_fraction": 0.50,
        "inspiration_boost_fraction": 0.50,
        "special_notes": ("중국: 유레카/영감 50% 적용 -> 50% 정지 규칙 사용",),
    },
    "CIVILIZATION_MAORI": {
        "settle_modifiers": SettleScoringModifiers(
            starts_in_ocean=True,
            forbid_bonus_harvest=True,
            coastal_priority=0.8,
            appeal_priority=0.6,
        ),
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("마오리(쿠페): 1턴 해상 시작(육지 항해 정착), 보너스 자원 수확 불가",),
    },
    "CIVILIZATION_VIETNAM": {
        "district_rules": DistrictPlacementRules(
            require_feature_woods_rainforest_marsh=True,
            unique_specialty_district="DISTRICT_THANH",
        ),
        "settle_modifiers": SettleScoringModifiers(rainforest_bonus=0.9),
        "special_notes": ("베트남: 모든 육상 전문 구획은 숲·열대우림·습지 타일에만 건설 가능",),
    },
    "CIVILIZATION_GAUL": {
        "district_rules": DistrictPlacementRules(
            forbid_adjacent_to_city_center=True,
            unique_specialty_district="DISTRICT_OPPIDUM",
        ),
        "early_war_threat_bias": 0.7,
        "special_notes": ("갈리아: 전문 구획을 도심 인접 타일에 배치 불가 / 오피둠으로 도제제도 해금",),
    },
    "CIVILIZATION_MAYA": {
        "district_rules": DistrictPlacementRules(
            campus_adjacent_to_plantations_farms=True,
            unique_specialty_district="DISTRICT_OBSERVATORY",
        ),
        "settle_modifiers": SettleScoringModifiers(
            no_fresh_water_housing=True,
            capital_six_tile_bonus=True,
        ),
        "special_notes": ("마야: 수도 6타일 이내 +10% / 밖 -15%, 담수 보너스 없음(농장 주거)",),
    },
    "CIVILIZATION_RUSSIA": {
        "district_rules": DistrictPlacementRules(unique_specialty_district="DISTRICT_LAVRA"),
        "settle_modifiers": SettleScoringModifiers(tundra_bonus=1.0),
        "faith_engine_bias": 1.0,
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("러시아: 툰드라 고가치 + 라브라 반값 + 공허의 노래꾼 합창 S++ 시너지",),
    },
    "CIVILIZATION_CANADA": {
        "settle_modifiers": SettleScoringModifiers(tundra_bonus=0.9, appeal_priority=0.7),
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("캐나다: 기습 전쟁 불가/면역, 툰드라 농장·광산·국립공원 특화",),
    },
    "CIVILIZATION_MALI": {
        "district_rules": DistrictPlacementRules(unique_specialty_district="DISTRICT_SUGUBA"),
        "settle_modifiers": SettleScoringModifiers(desert_bonus=1.0),
        "gold_buy_bias": 1.0,
        "faith_engine_bias": 0.7,
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("말리: 건물/유닛 생산 -30% -> 수구바·골드/신앙 구매 중심 운영 필수",),
    },
    "CIVILIZATION_PORTUGAL": {
        "settle_modifiers": SettleScoringModifiers(coastal_priority=1.0),
        "gold_buy_bias": 0.9,
        "coastal_only_intl_trade": True,
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("포르투갈: 국제 교역로는 해안/항만 도시 전용 + 미네르바 부엉이 S++ 시너지",),
    },
    "CIVILIZATION_KOREA": {
        "district_rules": DistrictPlacementRules(
            campus_must_be_isolated_hills=True,
            unique_specialty_district="DISTRICT_SEOWON",
        ),
        "special_notes": ("한국: 서원은 언덕 전용(기본 +4, 인접 구획당 -1) -> 타 구획과 분리 배치",),
    },
    "CIVILIZATION_GERMANY": {
        "district_rules": DistrictPlacementRules(
            iz_commercial_major_adjacency=True,
            unique_specialty_district="DISTRICT_HANSA",
        ),
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("독일: 한자 + 상업중심지(+2) + 미네르바 황금 금고 + 독점 기업 시너지",),
    },
    "CIVILIZATION_KHMER": {
        "faith_engine_bias": 1.0,
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("크메르: 강변 성지+송수로 폭성장 + 공허의 노래꾼 합창 S++ 시너지",),
    },
    "CIVILIZATION_ETHIOPIA": {
        "faith_engine_bias": 1.0,
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("에티오피아: 언덕 도시 신앙->과학/문화 15% + 공허의 노래꾼 20% 중첩!",),
    },
    "CIVILIZATION_BYZANTIUM": {
        "district_rules": DistrictPlacementRules(unique_specialty_district="DISTRICT_HIPPODROME"),
        "faith_engine_bias": 0.7,
        "early_war_threat_bias": 0.8,
        "preferred_society": SecretSocietyType.SANGUINE_PACT,
        "special_notes": ("비잔티움: 성전 + 히포드롬 무료 기병 스팸 정복/종교 특화",),
    },
    "CIVILIZATION_GRAN_COLOMBIA": {
        "early_war_threat_bias": 0.9,
        "preferred_society": SecretSocietyType.SANGUINE_PACT,
        "special_notes": ("그란 콜롬비아: 전 유닛 이동력 +1, 승급 시 턴 종료 없음(전술 최강)",),
    },
    "CIVILIZATION_JAPAN": {
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("일본: 모든 구획 인접 +1(메이지 유신) -> 초밀집 클러스터 솔버 극대화",),
    },
    "CIVILIZATION_INCA": {
        "settle_modifiers": SettleScoringModifiers(mountain_priority=1.0),
        "special_notes": ("잉카: 산악 타일 근무 + 계단식 농장 폭성장",),
    },
    "CIVILIZATION_BRAZIL": {
        "settle_modifiers": SettleScoringModifiers(rainforest_bonus=1.0, appeal_priority=0.7),
        "special_notes": ("브라질: 열대우림 보존(+1 인접 & +1 매력도) — 무분별한 정글 벌목 금지!",),
    },
    "CIVILIZATION_AUSTRALIA": {
        "settle_modifiers": SettleScoringModifiers(
            coastal_priority=0.6,
            appeal_priority=1.0,
            desert_bonus=0.4,
        ),
        "special_notes": ("호주: 매력도 +3/+4 구획 인접 보너스 극대화 (캠퍼스/상업/성지/극장)",),
    },
    "CIVILIZATION_SUMERIA": {
        "early_war_threat_bias": 0.9,
        "turn1_auto_friend": True,
        "special_notes": ("수메르: 전차 초반 러시 & 지구라트 (상대 AI일 시 첫 만남 즉시 우호 선언 가능)",),
    },
}

# --- Leader-level overrides (distinguishes alternate leaders & Leader Pass personas) ---
_LEADER_OVERRIDES: dict[str, dict[str, object]] = {
    "LEADER_MVEMBA": {
        "district_rules": DistrictPlacementRules(forbid_holy_site=True),
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("음벰바 아 은징가(콩고): 성지 건설 불가, 유물/조각/제품 위인 점수 폭발",),
    },
    "LEADER_NZINGA_MBANDE": {
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("은징가 음반데(콩고): 성지 가능 + 고향 대륙 모든 산출 +10% (독점 제품 시너지)",),
    },
    "LEADER_YONGLE": {
        "has_lijia_projects": True,
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("영락제(중국): 리가 프로젝트(식량/신앙/골드) + 인구 10+ 도시 보너스",),
    },
    "LEADER_T_ROOSEVELT": {
        "settle_modifiers": SettleScoringModifiers(appeal_priority=1.0),
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("불 무스 테디: 숨막히는 타일 인접 과학/문화 +2 -> 매력도 중심 정착",),
    },
    "LEADER_T_ROOSEVELT_ROUGHRIDER": {
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("러프 라이더 테디: 도시국가 교역로 사절 2배 + 미네르바 부엉이 S++ 시너지",),
    },
    "LEADER_PERICLES": {
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "victory_priors": {
            VictoryPath.CULTURE: 0.45,
            VictoryPath.SCIENCE: 0.35,
            VictoryPath.DIPLOMACY: 0.15,
            VictoryPath.DOMINATION: 0.05,
            VictoryPath.RELIGION: 0.0,
        },
        "special_notes": ("페리클레스: 종주국당 문화 +5% -> 미네르바 부엉이 S++ 시너지",),
    },
    "LEADER_TOKUGAWA": {
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("도쿠가와(일본): 국내 교역로(수도행) 구획당 과학/문화/골드 폭증 — 국제 교역 대신 국내 교역!",),
    },
    "LEADER_LUDWIG": {
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("루트비히 2세(독일): 미완공 불가사의 인접 구획당 문화 +2 + 한자 산업 시너지",),
    },
    "LEADER_THEODORA": {
        "faith_engine_bias": 1.0,
        "preferred_society": SecretSocietyType.VOIDSINGERS,
        "special_notes": ("테오도라(비잔티움): 성지 인접만큼 문화 + 농장 인접 -> 공허의 노래꾼 S++",),
    },
    "LEADER_GILGAMESH": {
        "turn1_auto_friend": True,
    },
    "LEADER_HAMMURABI": {
        "eureka_boost_fraction": 1.00,
        "science_rate_multiplier": 0.50,
    },
    "LEADER_KUPE": {
        "settle_modifiers": SettleScoringModifiers(
            starts_in_ocean=True,
            forbid_bonus_harvest=True,
            coastal_priority=0.8,
            appeal_priority=0.6,
        ),
    },
    "LEADER_LADY_TRIEU": {
        "district_rules": DistrictPlacementRules(
            require_feature_woods_rainforest_marsh=True,
            unique_specialty_district="DISTRICT_THANH",
        ),
    },
    "LEADER_AMBIORIX": {
        "district_rules": DistrictPlacementRules(
            forbid_adjacent_to_city_center=True,
            unique_specialty_district="DISTRICT_OPPIDUM",
        ),
    },
    "LEADER_LADY_SIX_SKY": {
        "district_rules": DistrictPlacementRules(
            campus_adjacent_to_plantations_farms=True,
            unique_specialty_district="DISTRICT_OBSERVATORY",
        ),
        "settle_modifiers": SettleScoringModifiers(
            no_fresh_water_housing=True,
            capital_six_tile_bonus=True,
        ),
    },
    "LEADER_MANSA_MUSA": {
        "gold_buy_bias": 1.0,
        "faith_engine_bias": 0.8,
    },
    "LEADER_SUNDIATA_KEITA": {
        "gold_buy_bias": 0.85,
        "preferred_society": SecretSocietyType.OWLS_OF_MINERVA,
        "special_notes": ("순디아타 케이타(말리): 걸작/시장 슬롯 + 위인 할인 -> 독점 제품 & 문화/과학 강력",),
    },
}


def resolve_civ_profile(civ_type: str, leader_type: str) -> CivProfile:
    """Resolve a compositional CivProfile for ANY Full-DLC random Civ + Leader pair."""
    civ_key = civ_type.upper()
    leader_key = leader_type.upper()

    merged: dict[str, object] = {
        "civ_type": civ_key,
        "leader_type": leader_key,
        "display_name": f"{leader_key} ({civ_key})",
    }
    notes: list[str] = []

    for source in (_CIV_OVERRIDES.get(civ_key), _LEADER_OVERRIDES.get(leader_key)):
        if not source:
            continue
        for k, v in source.items():
            if k == "special_notes" and isinstance(v, tuple):
                notes.extend(str(item) for item in v)
            else:
                merged[k] = v

    if notes:
        merged["special_notes"] = tuple(dict.fromkeys(notes))

    return CivProfile.model_validate(merged)
