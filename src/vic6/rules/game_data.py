"""Static Civilization VI Gathering Storm Full-DLC game reference tables.

Covers:
- Specialty districts & unique district mappings
- Monopolies & Corporations exact luxury-to-industry bonus table
- Secret Societies metadata & discovery triggers
- High-priority S-tier Wonders and milestone Techs/Civics
"""

from __future__ import annotations

from dataclasses import dataclass

from vic6.domain.state import SecretSocietyType


@dataclass(frozen=True, slots=True)
class LuxuryIndustryBonus:
    category: str          # SCIENCE / CULTURE / GOLD / FAITH / GROWTH / BUILDING_PROD / CIVILIAN_PROD / MILITARY_PROD
    industry_pct: int      # % bonus for Industry (2+ copies, Currency)
    corporation_pct: int   # % bonus for Corporation (3+ copies, Economics + Great Merchant)
    extra_housing: int = 0
    strategic_weight: float = 1.0  # Relative Deity macro priority


# Exact Gathering Storm Monopolies & Corporations luxury table (all 28 map luxuries).
LUXURY_INDUSTRY_BONUSES: dict[str, LuxuryIndustryBonus] = {
    # +15% / +30% Science (S+ tier for Science Victory & Spaceport city products)
    "RESOURCE_MERCURY": LuxuryIndustryBonus("SCIENCE", 15, 30, strategic_weight=1.45),
    "RESOURCE_TEA": LuxuryIndustryBonus("SCIENCE", 15, 30, strategic_weight=1.45),
    "RESOURCE_TURTLES": LuxuryIndustryBonus("SCIENCE", 15, 30, strategic_weight=1.45),
    # +30% / +60% Buildings Production (S+ tier for Research Labs, Factories, Universities)
    "RESOURCE_GYPSUM": LuxuryIndustryBonus("BUILDING_PROD", 30, 60, strategic_weight=1.35),
    "RESOURCE_MARBLE": LuxuryIndustryBonus("BUILDING_PROD", 30, 60, strategic_weight=1.35),
    # +30% / +60% Civilian Unit Production (S tier for Settlers / Builders / Royal Society)
    "RESOURCE_FURS": LuxuryIndustryBonus("CIVILIAN_PROD", 30, 60, strategic_weight=1.30),
    "RESOURCE_OLIVES": LuxuryIndustryBonus("CIVILIAN_PROD", 30, 60, strategic_weight=1.30),
    # +20% / +40% Culture (S tier for Feudalism/Globalization tempo & Culture Victory)
    "RESOURCE_COFFEE": LuxuryIndustryBonus("CULTURE", 20, 40, strategic_weight=1.25),
    "RESOURCE_SILK": LuxuryIndustryBonus("CULTURE", 20, 40, strategic_weight=1.25),
    "RESOURCE_SPICES": LuxuryIndustryBonus("CULTURE", 20, 40, strategic_weight=1.25),
    "RESOURCE_WINE": LuxuryIndustryBonus("CULTURE", 20, 40, strategic_weight=1.25),
    # +20% / +40% Growth & +3 / +6 Housing (Strong Pingala / Capital scaling)
    "RESOURCE_COCOA": LuxuryIndustryBonus("GROWTH", 20, 40, extra_housing=3, strategic_weight=1.20),
    "RESOURCE_HONEY": LuxuryIndustryBonus("GROWTH", 20, 40, extra_housing=3, strategic_weight=1.20),
    "RESOURCE_SALT": LuxuryIndustryBonus("GROWTH", 20, 40, extra_housing=3, strategic_weight=1.20),
    "RESOURCE_SUGAR": LuxuryIndustryBonus("GROWTH", 20, 40, extra_housing=3, strategic_weight=1.20),
    # +25% / +50% Gold (Synergizes with Owls of Minerva & Mali/Portugal)
    "RESOURCE_DIAMONDS": LuxuryIndustryBonus("GOLD", 25, 50, strategic_weight=1.15),
    "RESOURCE_JADE": LuxuryIndustryBonus("GOLD", 25, 50, strategic_weight=1.15),
    "RESOURCE_SILVER": LuxuryIndustryBonus("GOLD", 25, 50, strategic_weight=1.15),
    "RESOURCE_TRUFFLES": LuxuryIndustryBonus("GOLD", 25, 50, strategic_weight=1.15),
    # +25% / +50% Faith (S+ tier with Voidsingers Chorus or Monumentality Golden Age!)
    "RESOURCE_AMBER": LuxuryIndustryBonus("FAITH", 25, 50, strategic_weight=1.15),
    "RESOURCE_DYES": LuxuryIndustryBonus("FAITH", 25, 50, strategic_weight=1.15),
    "RESOURCE_INCENSE": LuxuryIndustryBonus("FAITH", 25, 50, strategic_weight=1.15),
    "RESOURCE_PEARLS": LuxuryIndustryBonus("FAITH", 25, 50, strategic_weight=1.15),
    # +30% / +60% Military Units (S tier for Timing Push / Domination / Survival)
    "RESOURCE_CITRUS": LuxuryIndustryBonus("MILITARY_PROD", 30, 60, strategic_weight=1.10),
    "RESOURCE_COTTON": LuxuryIndustryBonus("MILITARY_PROD", 30, 60, strategic_weight=1.10),
    "RESOURCE_IVORY": LuxuryIndustryBonus("MILITARY_PROD", 30, 60, strategic_weight=1.10),
    "RESOURCE_TOBACCO": LuxuryIndustryBonus("MILITARY_PROD", 30, 60, strategic_weight=1.10),
    "RESOURCE_WHALES": LuxuryIndustryBonus("MILITARY_PROD", 30, 60, strategic_weight=1.10),
}

# Standard specialty districts that participate in the 40% / 25% District Discount formula.
SPECIALTY_DISTRICTS: frozenset[str] = frozenset(
    {
        "DISTRICT_HOLY_SITE",
        "DISTRICT_CAMPUS",
        "DISTRICT_ENCAMPMENT",
        "DISTRICT_HARBOR",
        "DISTRICT_COMMERCIAL_HUB",
        "DISTRICT_ENTERTAINMENT_COMPLEX",
        "DISTRICT_THEATER",
        "DISTRICT_INDUSTRIAL_ZONE",
        "DISTRICT_WATER_ENTERTAINMENT_COMPLEX",
        "DISTRICT_AERODROME",
        "DISTRICT_GOVERNMENT",
        "DISTRICT_DIPLOMATIC_QUARTER",
        "DISTRICT_PRESERVE",
    }
)

# Government Plaza & Diplomatic Quarter receive 25% discount instead of 40%.
QUARTER_DISCOUNT_DISTRICTS: frozenset[str] = frozenset(
    {
        "DISTRICT_GOVERNMENT",
        "DISTRICT_DIPLOMATIC_QUARTER",
    }
)

# Unique districts -> canonical base district (unique districts are ALWAYS 50% cost and never
# need the 40% discount, though completing them DOES count toward total completed B!).
UNIQUE_DISTRICT_TO_BASE: dict[str, str] = {
    "DISTRICT_LAVRA": "DISTRICT_HOLY_SITE",
    "DISTRICT_SEOWON": "DISTRICT_CAMPUS",
    "DISTRICT_OBSERVATORY": "DISTRICT_CAMPUS",
    "DISTRICT_IKANDA": "DISTRICT_ENCAMPMENT",
    "DISTRICT_THANH": "DISTRICT_ENCAMPMENT",  # Non-specialty in-game; handled in CivProfile
    "DISTRICT_ROYAL_NAVY_DOCKYARD": "DISTRICT_HARBOR",
    "DISTRICT_COTHON": "DISTRICT_HARBOR",
    "DISTRICT_SUGUBA": "DISTRICT_COMMERCIAL_HUB",
    "DISTRICT_STREET_CARNIVAL": "DISTRICT_ENTERTAINMENT_COMPLEX",
    "DISTRICT_HIPPODROME": "DISTRICT_ENTERTAINMENT_COMPLEX",
    "DISTRICT_ACROPOLIS": "DISTRICT_THEATER",
    "DISTRICT_HANSA": "DISTRICT_INDUSTRIAL_ZONE",
    "DISTRICT_OPPIDUM": "DISTRICT_INDUSTRIAL_ZONE",
    "DISTRICT_COPACABANA": "DISTRICT_WATER_ENTERTAINMENT_COMPLEX",
    "DISTRICT_BATH": "DISTRICT_AQUEDUCT",
    "DISTRICT_MBANZA": "DISTRICT_NEIGHBORHOOD",
}

# Core Secret Societies metadata (discovery trigger & key synergy tags).
SECRET_SOCIETY_INFO: dict[SecretSocietyType, dict[str, str]] = {
    SecretSocietyType.OWLS_OF_MINERVA: {
        "name_ko": "미네르바의 부엉이",
        "trigger": "SEND_ENVOY_TO_CITY_STATE",
        "t1": "+1 경제 정책 슬롯, 도시국가 교역로당 사절 +1",
        "t2": "황금 금고(은행 대체): 상업 인접=문화 + 항만 보유 시 교역로 +1",
        "t3": "스파이 +2, 국고 이자 +3%/턴",
        "monopoly_synergy": "상업중심지/황금금고 → 위대한 상인 폭증 + 증권거래소 제품 슬롯",
    },
    SecretSocietyType.VOIDSINGERS: {
        "name_ko": "공허의 노래꾼",
        "trigger": "ENTER_GOODY_HUT",
        "t1": "고대 신의 오벨리스크(기념비 대체): 신앙 +4, 범용 걸작/제품 슬롯 +1",
        "t2": "합창: 도시 신앙의 20%를 과학·문화·골드로 추가 획득",
        "t3": "광신도: 공허의 성유물 및 충성도 공격",
        "monopoly_synergy": "모든 도시 오벨리스크에 초반부터 기업 제품(Product) 슬롯 장착 가능",
    },
    SecretSocietyType.SANGUINE_PACT: {
        "name_ko": "핏빛 서약",
        "trigger": "CLEAR_BARBARIAN_OUTPOST",
        "t1": "불사 뱀파이어 유닛 (최강 훈련 유닛 전투력 계승 + 처치 시 영구 성장)",
        "t2": "뱀파이어 성: 인접 6타일 산출량을 수도로 직접 복제 (우주공항 폭생산)",
        "t3": "적 전투력 -5 오라 및 방어 무시",
        "monopoly_synergy": "군사 산업(+30%/+60%) + 뱀파이어 성 수도 폭생산",
    },
    SecretSocietyType.HERMETIC_ORDER: {
        "name_ko": "헤르메스 결사",
        "trigger": "DISCOVER_NATURAL_WONDER",
        "t1": "지맥(Ley Line) 공개: 모든 전문 구획 +2 표준 인접",
        "t2": "연금술 협회(대학 대체): 캠퍼스 인접만큼 생산력 + 위대한 기술자/상인 점수",
        "t3": "획득한 모든 위인당 지맥 산출량 +1",
        "monopoly_synergy": "연금술 협회 위대한 상인 점수 (단, 영토 내 지맥 0개 RNG 리스크 존재)",
    },
}

# Milestone techs/civics that drive Deity tempo and Monopolies/Corporations timing.
KEY_TECH_MILESTONES: tuple[str, ...] = (
    "TECH_ARCHERY",
    "TECH_WRITING",
    "TECH_CURRENCY",          # Unlocks Commercial Hub + Monopolies INDUSTRIES!
    "TECH_APPRENTICESHIP",
    "TECH_INDUSTRIALIZATION",
    "TECH_ECONOMICS",         # Unlocks Monopolies CORPORATIONS!
    "TECH_CHEMISTRY",
    "TECH_ROCKETRY",
    "TECH_SMART_MATERIALS",
    "TECH_OFFWORLD_MISSION",
)

KEY_CIVIC_MILESTONES: tuple[str, ...] = (
    "CIVIC_POLITICAL_PHILOSOPHY",
    "CIVIC_FEUDALISM",        # Serfdom (+2 builder charges) spike
    "CIVIC_CIVIL_SERVICE",
    "CIVIC_GUILDS",
    "CIVIC_MERCANTILISM",
    "CIVIC_ENLIGHTENMENT",
    "CIVIC_GLOBALIZATION",
)

# S-tier Deity Wonders that reliably pay off even against +80% Deity production.
HIGH_VALUE_WONDERS: dict[str, str] = {
    "BUILDING_KILWA_KISIWANI": "S+ (과학/문화/생산 도시국가 종주국 2개 시 제국 전체 +15% 산출)",
    "BUILDING_FORBIDDEN_CITY": "S (와일드카드 정책 슬롯 +1)",
    "BUILDING_COLOSSEUM": "S (반경 6타일 쾌적도 +2 & 문화 +2 — 행복/황홀 임계치 돌파)",
    "BUILDING_MAUSOLEUM_AT_HALICARNASSUS": "S (위대한 기술자 충전치 +1 — 우주공학 위인 2배)",
    "BUILDING_ORACLE": "A+ (위인 점수 +2, 위인 신앙 구매 -25% — 공허/신앙 시너지)",
    "BUILDING_RUHR_VALLEY": "A+ (우주공항 핵심 도시 생산력 +20% 및 광산/채석장 +1)",
    "BUILDING_OXFORD_UNIVERSITY": "A (도시 과학 +20% & 무료 기술 2개)",
    "BUILDING_BIG_BEN": "A (경제 정책 슬롯 +1 & 국고 +50% — 미네르바/독점 골드 시너지)",
    "BUILDING_STATUE_OF_LIBERTY": "A (외교 승리 +4점 마감)",
}
