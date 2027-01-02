"""Exact Policy Card Delta Optimizer, Automated AI Trade Arbitrage & Era Score Golden-Age Pacer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from vic6.domain.actions import Action, ProposeDealAction, SetPoliciesAction
from vic6.domain.state import GameState, SecretSocietyType
from vic6.domain.trace import CandidateEval, DecisionTrace
from vic6.rules.civ_profiles import CivProfile

# Government slot blueprints: (military, economic, diplomatic, wildcard)
GOVERNMENT_SLOTS: dict[str, tuple[int, int, int, int]] = {
    "GOVERNMENT_CHIEFDOM": (1, 1, 0, 0),
    "GOVERNMENT_AUTOCRACY": (2, 1, 0, 1),
    "GOVERNMENT_OLIGARCHY": (1, 1, 1, 1),
    "GOVERNMENT_CLASSICAL_REPUBLIC": (0, 2, 1, 1),
    "GOVERNMENT_MONARCHY": (3, 1, 1, 1),
    "GOVERNMENT_THEOCRACY": (2, 2, 1, 1),
    "GOVERNMENT_MERCHANT_REPUBLIC": (1, 2, 1, 2),
    "GOVERNMENT_FASCISM": (4, 1, 1, 2),
    "GOVERNMENT_COMMUNISM": (3, 3, 1, 1),
    "GOVERNMENT_DEMOCRACY": (1, 3, 2, 2),
}

# Policy category mapping: "MILITARY" | "ECONOMIC" | "DIPLOMATIC" | "WILDCARD"
POLICY_SLOTS: dict[str, str] = {
    # Military
    "POLICY_DISCIPLINE": "MILITARY",
    "POLICY_AGOGE": "MILITARY",
    "POLICY_CONSCRIPTION": "MILITARY",
    "POLICY_RETAINERS": "MILITARY",
    "POLICY_PROFESSIONAL_ARMY": "MILITARY",
    "POLICY_FEUDAL_CONTRACT": "MILITARY",
    "POLICY_CHIVALRY": "MILITARY",
    "POLICY_LIMES": "MILITARY",
    # Economic
    "POLICY_GOD_KING": "ECONOMIC",
    "POLICY_URBAN_PLANNING": "ECONOMIC",
    "POLICY_ILKUM": "ECONOMIC",
    "POLICY_COLONIZATION": "ECONOMIC",
    "POLICY_SERFDOM": "ECONOMIC",
    "POLICY_NATURAL_PHILOSOPHY": "ECONOMIC",
    "POLICY_TOWN_CHARTERS": "ECONOMIC",
    "POLICY_CRAFTSMEN": "ECONOMIC",
    "POLICY_SCRIPTURE": "ECONOMIC",
    "POLICY_RATIONALISM": "ECONOMIC",
    "POLICY_FREE_MARKET": "ECONOMIC",
    "POLICY_FIVE_YEAR_PLAN": "ECONOMIC",
    "POLICY_CARAVANSARIES": "ECONOMIC",
    "POLICY_TRIANGULAR_TRADE": "ECONOMIC",
    # Diplomatic
    "POLICY_DIPLOMATIC_LEAGUE": "DIPLOMATIC",
    "POLICY_CHARISMATIC_LEADER": "DIPLOMATIC",
    "POLICY_MACHIAVELLIANISM": "DIPLOMATIC",
    "POLICY_WISSELBANKEN": "DIPLOMATIC",
    "POLICY_INTERNATIONAL_SPACE_AGENCY": "DIPLOMATIC",
    # Wildcard
    "POLICY_LITERARY_TRADITION": "WILDCARD",
    "POLICY_REVELATION": "WILDCARD",
}


class EraPacingMode(StrEnum):
    GOLDEN_LOCKED_CONSERVE = "GOLDEN_LOCKED_CONSERVE"
    GOLDEN_SPRINT = "GOLDEN_SPRINT"
    DARK_AGE_AVOID = "DARK_AGE_AVOID"
    NORMAL_PACE = "NORMAL_PACE"


@dataclass(frozen=True, slots=True)
class EraPacingStatus:
    mode: EraPacingMode
    era_score: int
    dark_gap: int
    golden_gap: int
    turns_remaining: int | None
    guidance: str


def government_slot_counts(state: GameState, profile: CivProfile) -> tuple[int, int, int, int]:
    """Return `(mil, econ, diplo, wild)` slots including Owls of Minerva (+1 Econ) & Greece/Wonders."""
    mil, econ, diplo, wild = GOVERNMENT_SLOTS.get(state.empire.current_government, (1, 1, 0, 0))
    if (
        state.modes.secret_societies
        and state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA
    ):
        econ += 1  # Owls Lv1: +1 Economic policy slot!
    if profile.civ_type == "CIVILIZATION_GREECE":
        wild += 1
    if any("BUILDING_FORBIDDEN_CITY" in c.buildings for c in state.my_cities):
        wild += 1
    if any("BUILDING_BIG_BEN" in c.buildings for c in state.my_cities):
        econ += 1
    if any("BUILDING_POTALA_PALACE" in c.buildings for c in state.my_cities):
        diplo += 1
    return (mil, econ, diplo, wild)


def score_policy_card(policy_type: str, state: GameState) -> float:
    """Compute exact per-turn Empire-equivalent value of slotting `policy_type` right now."""
    n_cities = max(1, len(state.my_cities))
    n_units = len(state.my_units)
    n_campuses = sum(1 for c in state.my_cities if "DISTRICT_CAMPUS" in c.districts)
    n_comm = sum(1 for c in state.my_cities if "DISTRICT_COMMERCIAL_HUB" in c.districts)
    n_iz = sum(1 for c in state.my_cities if "DISTRICT_INDUSTRIAL_ZONE" in c.districts)
    n_hs = sum(1 for c in state.my_cities if "DISTRICT_HOLY_SITE" in c.districts)
    building_settlers = sum(
        1 for c in state.my_cities if c.current_production == "UNIT_SETTLER"
    )
    building_builders = sum(
        1 for c in state.my_cities if c.current_production == "UNIT_BUILDER"
    )
    building_early_mil = sum(
        1
        for c in state.my_cities
        if c.current_production in {"UNIT_WARRIOR", "UNIT_SLINGER", "UNIT_ARCHER", "UNIT_SPEARMAN"}
    )
    st = state.standard_turn
    is_owls = state.empire.secret_societies.joined == SecretSocietyType.OWLS_OF_MINERVA
    has_pantheon = state.empire.faith >= 25.0 or st >= 28

    # --- Economic ---
    if policy_type == "POLICY_GOD_KING":
        return 12.0 if not has_pantheon else 1.0  # Swap out immediately after Pantheon!
    if policy_type == "POLICY_URBAN_PLANNING":
        return float(n_cities) * 3.0
    if policy_type == "POLICY_COLONIZATION":
        return building_settlers * 16.0 + (6.0 if n_cities < 6 and st >= 20 else 0.0)
    if policy_type == "POLICY_SERFDOM":
        return 26.0 + building_builders * 20.0  # S++ defining card in Civ 6!
    if policy_type == "POLICY_ILKUM":
        return building_builders * 11.0 + 3.0
    if policy_type == "POLICY_NATURAL_PHILOSOPHY":
        return n_campuses * 9.5
    if policy_type == "POLICY_FIVE_YEAR_PLAN":
        return n_campuses * 9.5 + n_iz * 10.5
    if policy_type == "POLICY_TOWN_CHARTERS":
        # With Owls Gilded Vault, Commercial Hub adjacency also yields Culture!
        mult = 11.0 if is_owls else 6.0
        return n_comm * mult
    if policy_type == "POLICY_CRAFTSMEN":
        return n_iz * 10.5
    if policy_type == "POLICY_SCRIPTURE":
        return n_hs * (9.5 if state.empire.secret_societies.joined == SecretSocietyType.VOIDSINGERS else 5.5)
    if policy_type == "POLICY_RATIONALISM":
        high_pop_campuses = sum(
            1 for c in state.my_cities if "DISTRICT_CAMPUS" in c.districts and c.population >= 10
        )
        return n_campuses * 7.0 + high_pop_campuses * 14.0
    if policy_type == "POLICY_FREE_MARKET":
        return n_comm * 7.0
    if policy_type == "POLICY_CARAVANSARIES":
        return state.empire.trade_routes_used * 2.5
    if policy_type == "POLICY_TRIANGULAR_TRADE":
        return state.empire.trade_routes_used * 6.5

    # --- Military ---
    if policy_type == "POLICY_DISCIPLINE":
        return 12.0 if st <= 45 else 2.0
    if policy_type == "POLICY_AGOGE":
        return building_early_mil * 14.0 + (4.0 if st <= 50 else 0.0)
    if policy_type == "POLICY_FEUDAL_CONTRACT":
        return 8.0 if st >= 60 else 2.0
    if policy_type == "POLICY_CONSCRIPTION":
        return max(0.0, (n_units - 2) * 2.2)
    if policy_type == "POLICY_RETAINERS":
        unhappy = sum(1 for c in state.my_cities if c.net_amenities <= 0 or c.net_amenities in (2, 4))
        return unhappy * 8.0 + 3.0
    if policy_type == "POLICY_PROFESSIONAL_ARMY":
        return 18.0 if state.empire.treasury_gold >= 240.0 and n_units >= 4 else 2.0

    # --- Diplomatic ---
    if policy_type == "POLICY_DIPLOMATIC_LEAGUE":
        return 16.0 if state.empire.envoys_unspent > 0 else 2.0
    if policy_type == "POLICY_CHARISMATIC_LEADER":
        return 7.0
    if policy_type == "POLICY_WISSELBANKEN":
        return state.empire.trade_routes_used * 9.0
    if policy_type == "POLICY_MACHIAVELLIANISM":
        return 11.0 if st >= 120 else 3.0
    if policy_type == "POLICY_INTERNATIONAL_SPACE_AGENCY":
        return 35.0 if st >= 170 else 10.0

    return 2.0


def optimize_policy_cards(
    state: GameState,
    profile: CivProfile,
) -> tuple[SetPoliciesAction | None, DecisionTrace | None]:
    """Compute exact highest-delta Policy Card loadout whenever a free policy swap is available."""
    if not state.empire.can_change_policies_free or not state.empire.unlocked_policies:
        return None, None

    mil_cap, econ_cap, diplo_cap, wild_cap = government_slot_counts(state, profile)
    scored = [
        (score_policy_card(p, state), p, POLICY_SLOTS.get(p, "WILDCARD"))
        for p in dict.fromkeys(state.empire.unlocked_policies)
    ]
    scored.sort(key=lambda item: item[0], reverse=True)

    picked: list[str] = []
    used: set[str] = set()

    def _fill(slot_kind: str, cap: int) -> None:
        count = 0
        for _sc, pol, pkind in scored:
            if count >= cap:
                break
            if pol in used:
                continue
            if slot_kind == "WILDCARD" or pkind == slot_kind:
                picked.append(pol)
                used.add(pol)
                count += 1

    _fill("MILITARY", mil_cap)
    _fill("ECONOMIC", econ_cap)
    _fill("DIPLOMATIC", diplo_cap)
    _fill("WILDCARD", wild_cap)

    new_score = round(sum(score_policy_card(p, state) for p in picked), 2)
    old_score = round(sum(score_policy_card(p, state) for p in state.empire.active_policies), 2)
    delta = round(new_score - old_score, 2)

    if set(picked) == set(state.empire.active_policies) or delta <= 0.5:
        return None, None

    act = SetPoliciesAction(policies=tuple(picked))
    trace = DecisionTrace(
        turn=state.turn,
        subsystem="POLICY_DELTA",
        subject=f"정책 카드 최적화 ({state.empire.current_government})",
        chosen=CandidateEval(
            action=act,
            score=new_score,
            components={"new_score": new_score, "old_score": old_score, "delta": delta},
            rationale=(
                f"최적 정책 교체: {', '.join(picked)} "
                f"[기존 {old_score:.1f} -> {new_score:.1f}, 델타 {delta:+.1f}]"
            ),
        ),
        alternatives=(
            CandidateEval(
                action=SetPoliciesAction(policies=state.empire.active_policies),
                score=old_score,
                components={"old_score": old_score},
                rationale=f"기존 정책 유지 ({', '.join(state.empire.active_policies) or '없음'})",
            ),
        ),
    )
    return act, trace


def plan_trade_arbitrage(state: GameState) -> tuple[list[Action], list[DecisionTrace]]:
    """Monetize surplus luxuries (count>=2), safe Open Borders, and early Diplomatic Favor."""
    actions: list[Action] = []
    traces: list[DecisionTrace] = []

    trade_partners = [
        r
        for r in state.met_major_rivals
        if not r.at_war and (r.gold >= 120.0 or r.gold_per_turn >= 8.0)
    ]
    if not trade_partners:
        return actions, traces

    # Sort richest AI first to extract max GPT / lump gold
    trade_partners.sort(key=lambda r: (r.gold_per_turn * 10.0 + r.gold), reverse=True)

    # 1. Sell surplus luxuries (keep 1 copy for our own +4 amenities; extra copies earn 0 amenities!)
    for lux_name, count in sorted(state.empire.luxury_counts.items()):
        if count < 2:
            continue
        surplus = count - 1
        for partner in trade_partners[:surplus]:
            ask_gpt = min(12, max(6, int(partner.gold_per_turn * 0.4)))
            act = ProposeDealAction(
                target_player_id=partner.player_id,
                offer_items=(f"RESOURCE:{lux_name}:1",),
                request_items=(f"GPT:{ask_gpt}",),
            )
            actions.append(act)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="TRADE_ARBITRAGE",
                    subject=f"잉여 사치자원 판매 -> {partner.leader_type}",
                    chosen=CandidateEval(
                        action=act,
                        score=float(ask_gpt * 30),
                        components={"expected_30t_gold": float(ask_gpt * 30)},
                        rationale=f"잉여 {lux_name}({count}개 보유) 1개 판매 -> 턴당 {ask_gpt}G 확보",
                    ),
                )
            )

    # 2. Open Borders: actively acquire THEIR Open Borders for continental scouting + sell ours safely!
    early_empire_done = (
        state.empire.civics.get("CIVIC_EARLY_EMPIRE") is not None
        and state.empire.civics["CIVIC_EARLY_EMPIRE"].completed
    )
    for partner in state.met_major_rivals:
        if partner.at_war:
            continue
        vp = partner.victory_progress
        is_culture_threat = (
            vp.monopoly_tourism_modifier_pct >= 60.0
            or (vp.culture_needed_tourists > 0 and vp.culture_visiting_tourists >= vp.culture_needed_tourists * 0.5)
        )
        # 2A. Request Open Borders FROM partner so our Scouts can explore past closed borders!
        if (
            early_empire_done
            and not partner.open_borders_to_us
            and state.empire.treasury_gold >= 30.0
            and state.standard_turn <= 160
        ):
            if not is_culture_threat and not partner.open_borders_from_us:
                act = ProposeDealAction(
                    target_player_id=partner.player_id,
                    offer_items=("OPEN_BORDERS", "GOLD:15"),
                    request_items=("OPEN_BORDERS",),
                )
            else:
                act = ProposeDealAction(
                    target_player_id=partner.player_id,
                    offer_items=("GOLD:30",),
                    request_items=("OPEN_BORDERS",),
                )
            actions.append(act)
            traces.append(
                DecisionTrace(
                    turn=state.turn,
                    subsystem="SCOUT_OPEN_BORDERS",
                    subject=f"정찰용 국경 개방 확보 -> {partner.leader_type}",
                    chosen=CandidateEval(
                        action=act,
                        score=45.0,
                        components={"scouting_open_borders": 45.0},
                        rationale=f"{partner.leader_type} 국경 개방 확보 (정찰병 통과·도시국가/부족마을 탐색)",
                    ),
                )
            )
            continue
        if (
            partner in trade_partners
            and not partner.open_borders_from_us
            and not is_culture_threat
            and partner.gold >= 30.0
        ):
            act = ProposeDealAction(
                target_player_id=partner.player_id,
                offer_items=("OPEN_BORDERS",),
                request_items=("GOLD:30",),
            )
            actions.append(act)

    # 3. Early Diplomatic Favor liquidation (Turns 1-110 before World Congress late votes)
    if state.standard_turn <= 110 and state.empire.diplomatic_favor >= 20:
        best_buyer = trade_partners[0]
        sell_amt = min(20, state.empire.diplomatic_favor)
        act = ProposeDealAction(
            target_player_id=best_buyer.player_id,
            offer_items=(f"DIPLO_FAVOR:{sell_amt}",),
            request_items=(f"GOLD:{sell_amt * 7}",),
        )
        actions.append(act)

    return actions, traces


def evaluate_era_score_pacing(state: GameState) -> EraPacingStatus:
    """10-turn countdown Golden Age pacer & Dark Age prevention controller."""
    score = state.empire.era_score
    dark_gap = max(0, state.empire.era_dark_threshold - score)
    golden_gap = max(0, state.empire.era_golden_threshold - score)
    turns_left = state.empire.turns_until_era_end

    if golden_gap == 0:
        return EraPacingStatus(
            mode=EraPacingMode.GOLDEN_LOCKED_CONSERVE,
            era_score=score,
            dark_gap=0,
            golden_gap=0,
            turns_remaining=turns_left,
            guidance="황금기 확정! 시대 종료 전 불필요한 추가 시대점수 트리거는 다음 시대로 보존",
        )

    if turns_left is not None and turns_left <= 10:
        if dark_gap > 0:
            return EraPacingStatus(
                mode=EraPacingMode.DARK_AGE_AVOID,
                era_score=score,
                dark_gap=dark_gap,
                golden_gap=golden_gap,
                turns_remaining=turns_left,
                guidance=f"암흑기 위험 ({turns_left}턴 남음, {dark_gap}점 부족): 주둔지 제거·종주국·고인접 구획 긴급 확보!",
            )
        if golden_gap <= 8:
            return EraPacingStatus(
                mode=EraPacingMode.GOLDEN_SPRINT,
                era_score=score,
                dark_gap=0,
                golden_gap=golden_gap,
                turns_remaining=turns_left,
                guidance=f"황금기 스프린트 ({turns_left}턴 남음, {golden_gap}점 부족): +3/+4 구획·고유유닛·종주국으로 기념비성 황금기 진입!",
            )

    return EraPacingStatus(
        mode=EraPacingMode.NORMAL_PACE,
        era_score=score,
        dark_gap=dark_gap,
        golden_gap=golden_gap,
        turns_remaining=turns_left,
        guidance=f"정상 시대점수 페이싱 (현재 {score}, 황금기까지 {golden_gap}점)",
    )
