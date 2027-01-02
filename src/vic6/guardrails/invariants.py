"""Deterministic pre-EndTurn Hard Invariant Guardrails.

Inspired by CivBench empirical findings: even strong strategic plans lose games when
the engine fails to check visible threats or drops routine economic invariants.
Every rule here runs deterministically every turn with zero LLM dependency.
"""

from __future__ import annotations

from vic6.domain.hex_grid import hex_distance
from vic6.domain.state import GameState
from vic6.domain.trace import AlertSeverity, GuardrailAlert
from vic6.rules.civ_profiles import CivProfile
from vic6.rules.formulas import (
    deity_par_targets,
    estimate_rival_threats,
    evaluate_district_discount,
    rank_secret_societies,
)
from vic6.rules.game_data import LUXURY_INDUSTRY_BONUSES, SECRET_SOCIETY_INFO, SPECIALTY_DISTRICTS

_SEVERITY_ORDER: dict[AlertSeverity, int] = {
    AlertSeverity.CRITICAL: 0,
    AlertSeverity.HIGH: 1,
    AlertSeverity.MEDIUM: 2,
}


def run_hard_guardrails(state: GameState, profile: CivProfile) -> list[GuardrailAlert]:
    """Run all deterministic hard-invariant checks and return alerts sorted by severity."""
    alerts: list[GuardrailAlert] = []
    t = state.turn
    st = state.standard_turn

    # 1. Rival Victory Imminent (including Monopolies Tourism surge!)
    for threat in estimate_rival_threats(state):
        if threat.estimated_turns_to_win <= 35.0:
            sev = (
                AlertSeverity.CRITICAL
                if threat.estimated_turns_to_win <= 20.0
                else AlertSeverity.HIGH
            )
            alerts.append(
                GuardrailAlert(
                    code="RIVAL_VICTORY_IMMINENT",
                    severity=sev,
                    title=f"라이벌 {threat.victory_type} 승리 임박 ({threat.leader_type})",
                    detail=f"예상 잔여 {threat.estimated_turns_to_win:.0f}턴 — {threat.detail}",
                    recommended_fix=_counter_victory_advice(threat.victory_type),
                    turn=t,
                    entity_id=threat.player_id,
                    metrics={"estimated_ttw": round(threat.estimated_turns_to_win, 1)},
                )
            )

    # 2. Unprotected Civilian Within Enemy Threat Range
    friendly_military_coords = {
        u.coord for u in state.my_units if not u.is_civilian and not u.is_religious
    }
    for civ_unit in state.my_units:
        if not civ_unit.is_civilian:
            continue
        if civ_unit.coord in friendly_military_coords:
            continue
        for enemy in state.visible_enemy_units:
            if enemy.is_civilian or enemy.is_religious:
                continue
            dist = hex_distance(
                civ_unit.coord,
                enemy.coord,
                map_width=state.map_width,
                wrap_x=state.wrap_x,
            )
            threat_range = max(2, int(enemy.max_moves) + 1)
            if dist <= threat_range:
                alerts.append(
                    GuardrailAlert(
                        code="CIVILIAN_AT_RISK",
                        severity=AlertSeverity.CRITICAL,
                        title=f"무방비 민간인 포획 위험 ({civ_unit.unit_type})",
                        detail=(
                            f"좌표 ({civ_unit.coord.x},{civ_unit.coord.y})에서 "
                            f"{dist}타일 거리에 적 {enemy.unit_type} 포착"
                        ),
                        recommended_fix="즉시 안전 타일로 후퇴하거나 전투 유닛 호위 배치",
                        turn=t,
                        entity_id=civ_unit.unit_id,
                        metrics={"distance": float(dist)},
                    )
                )
                break

    # 3. Early Deity Rush Threat (Turns 1-60 Standard eq.)
    if st <= 60:
        my_mil = max(1, state.my_military_strength)
        for rival in state.met_major_rivals:
            if rival.is_friend or rival.is_ally:
                continue
            ratio = rival.military_strength / my_mil
            if ratio >= 1.8 and rival.military_strength >= 80:
                alerts.append(
                    GuardrailAlert(
                        code="EARLY_RUSH_THREAT",
                        severity=AlertSeverity.CRITICAL if rival.at_war else AlertSeverity.HIGH,
                        title=f"초반 신 난이도 러시 경보 ({rival.leader_type})",
                        detail=(
                            f"상대 군사력 {rival.military_strength} vs 아군 {my_mil} "
                            f"({ratio:.1f}배, {'전쟁 중' if rival.at_war else '비우호'})"
                        ),
                        recommended_fix="투석병/궁수·전사 긴급 전환, 언덕·강 방어선 형성 및 외교 사절단 점검",
                        turn=t,
                        entity_id=rival.player_id,
                        metrics={"military_ratio": round(ratio, 2)},
                    )
                )

    # 4. Turn-1 First-Contact Delegation Rule (massive early war reduction)
    if st <= 80 and state.empire.treasury_gold >= 25.0:
        for rival in state.met_major_rivals:
            if not rival.at_war and not rival.is_friend and not rival.delegation_sent:
                alerts.append(
                    GuardrailAlert(
                        code="MISSING_DELEGATION",
                        severity=AlertSeverity.HIGH,
                        title=f"첫 만남 사절단 미파견 ({rival.leader_type})",
                        detail="25골드로 즉시 관계 +3 확보 가능 (신 난이도 기습 전쟁 확률 대폭 감소)",
                        recommended_fix=f"플레이어 {rival.player_id}에게 즉시 사절단 파견",
                        turn=t,
                        entity_id=rival.player_id,
                    )
                )

    # 5. Dynamic Eureka / Inspiration Stop Rule (0% Babylon, 50% China, 60% Standard)
    cur_tech = state.empire.current_tech
    if cur_tech and cur_tech in state.empire.techs:
        tp = state.empire.techs[cur_tech]
        thresh = profile.eureka_stop_threshold
        if not tp.completed and not tp.boosted and tp.progress_ratio >= max(0.05, thresh - 0.02):
            alerts.append(
                GuardrailAlert(
                    code="EUREKA_OVERINVEST_RISK",
                    severity=AlertSeverity.HIGH,
                    title=f"유레카 초과 투자 경고 ({cur_tech})",
                    detail=(
                        f"현재 진행률 {tp.progress_ratio * 100:.0f}% "
                        f"(정지 기준 {thresh * 100:.0f}%, 미부스트)"
                    ),
                    recommended_fix="유레카 달성 가능 시 즉시 타 기술로 연구 전환하여 과학 손실 방지",
                    turn=t,
                    metrics={"progress_pct": round(tp.progress_ratio * 100.0, 1)},
                )
            )

    cur_civic = state.empire.current_civic
    if cur_civic and cur_civic in state.empire.civics:
        cp = state.empire.civics[cur_civic]
        c_thresh = profile.inspiration_stop_threshold
        if not cp.completed and not cp.boosted and cp.progress_ratio >= max(0.05, c_thresh - 0.02):
            alerts.append(
                GuardrailAlert(
                    code="INSPIRATION_OVERINVEST_RISK",
                    severity=AlertSeverity.HIGH,
                    title=f"영감 초과 투자 경고 ({cur_civic})",
                    detail=(
                        f"현재 진행률 {cp.progress_ratio * 100:.0f}% "
                        f"(정지 기준 {c_thresh * 100:.0f}%, 미부스트)"
                    ),
                    recommended_fix="영감 달성 가능 시 타 사회제도로 일시 전환",
                    turn=t,
                    metrics={"progress_pct": round(cp.progress_ratio * 100.0, 1)},
                )
            )

    # 6. Exact 40% / 25% District Cost Discount Available
    disc_ready: list[str] = []
    for d_type in sorted(SPECIALTY_DISTRICTS):
        res = evaluate_district_discount(state.empire.district_discount, d_type)
        if res.is_discounted:
            disc_ready.append(f"{d_type}({int(res.discount_rate * 100)}%↓ x{res.remaining_discounted_slots})")
    if disc_ready:
        alerts.append(
            GuardrailAlert(
                code="DISTRICT_DISCOUNT_AVAILABLE",
                severity=AlertSeverity.HIGH,
                title="구획 40%/25% 할인 발동 중",
                detail="할인 가능 구획: " + ", ".join(disc_ready[:4]),
                recommended_fix="생산력이 낮은 신규 도시부터 구획 타일을 선배치하여 할인 비용 영구 고정(Lock-in)",
                turn=t,
                metrics={"discounted_types": float(len(disc_ready))},
            )
        )

    # 7. Secret Societies Decision Ready (Default Mode ON)
    ss = state.empire.secret_societies
    if state.modes.secret_societies and ss.enabled and ss.joined is None and ss.discovered:
        ranked = rank_secret_societies(state, profile)
        top = ranked[0]
        if top.society in ss.discovered and state.empire.governor_titles_unspent > 0:
            name_ko = SECRET_SOCIETY_INFO[top.society]["name_ko"]
            alerts.append(
                GuardrailAlert(
                    code="SECRET_SOCIETY_OPTIMAL_READY",
                    severity=AlertSeverity.HIGH,
                    title=f"최적 비밀 결사 가입 가능 ({name_ko})",
                    detail=f"미사용 총독 타이틀 {state.empire.governor_titles_unspent}개 보유 — {top.rationale}",
                    recommended_fix=f"{name_ko} 즉시 임명 (1순위 점수 {top.score:.1f})",
                    turn=t,
                    metrics={"top_score": round(top.score, 2)},
                )
            )

    # 8. Monopolies & Corporations: Industry & Corporation Opportunities (Default Mode ON)
    if state.modes.monopolies_and_corporations and state.empire.monopolies.enabled:
        has_currency = _is_tech_done(state, "TECH_CURRENCY")
        has_economics = _is_tech_done(state, "TECH_ECONOMICS")
        for lux_type, status in sorted(state.empire.monopolies.luxuries.items()):
            bonus = LUXURY_INDUSTRY_BONUSES.get(lux_type)
            cat_label = f"{bonus.category} +{bonus.industry_pct}%" if bonus else "보너스"
            if has_currency and status.owned_improved >= 2 and not status.has_industry:
                alerts.append(
                    GuardrailAlert(
                        code="MONOPOLY_INDUSTRY_READY",
                        severity=AlertSeverity.HIGH,
                        title=f"산업 시설(Industry) 즉시 건설 가능 ({lux_type})",
                        detail=f"개선된 사치자원 {status.owned_improved}개 보유 ({cat_label})",
                        recommended_fix="건설자 1회 소모로 핵심 도시에 산업 시설 즉시 구축",
                        turn=t,
                        metrics={"owned_improved": float(status.owned_improved)},
                    )
                )
            if (
                has_economics
                and status.owned_improved >= 3
                and status.has_industry
                and not status.has_corporation
                and state.empire.monopolies.great_merchants_available > 0
            ):
                alerts.append(
                    GuardrailAlert(
                        code="MONOPOLY_CORPORATION_READY",
                        severity=AlertSeverity.HIGH,
                        title=f"기업(Corporation) 업그레이드 가능 ({lux_type})",
                        detail=f"사치자원 {status.owned_improved}개 + 위대한 상인 대기 중 (보너스 2배 + 제품 해금)",
                        recommended_fix="위대한 상인을 산업 타일로 이동해 기업 설립 및 제품 생산 개시",
                        turn=t,
                    )
                )

    # 9. Idle Trade Route Capacity
    idle_routes = state.empire.trade_routes_cap - state.empire.trade_routes_used
    if idle_routes > 0:
        alerts.append(
            GuardrailAlert(
                code="IDLE_TRADE_ROUTE_SLOT",
                severity=AlertSeverity.HIGH,
                title=f"유휴 교역로 슬롯 {idle_routes}개 방치",
                detail=f"사용 중 {state.empire.trade_routes_used}/{state.empire.trade_routes_cap}",
                recommended_fix="즉시 상인 생산/구매 및 배정 (미네르바 가입 시 도시국가 사절 교역 최우선)",
                turn=t,
                metrics={"idle_slots": float(idle_routes)},
            )
        )

    # 10. Idle Gold Hoarding
    gold_cap = 260.0 if st < 60 else (500.0 if st < 120 else 900.0)
    if state.empire.treasury_gold >= gold_cap:
        alerts.append(
            GuardrailAlert(
                code="IDLE_TREASURY_HOARDING",
                severity=AlertSeverity.MEDIUM,
                title=f"유휴 국고 과다 축적 ({state.empire.treasury_gold:.0f}G)",
                detail=f"기준치 {gold_cap:.0f}G 초과 — 초반/중반 골드 방치는 템포 손실",
                recommended_fix="건설자·기념비·곡창·도서관·타일 구매 또는 유닛 업그레이드에 즉시 투입",
                turn=t,
                metrics={"gold": round(state.empire.treasury_gold, 1)},
            )
        )

    # 11. City Loyalty Flip Risk & Amenity Thresholds
    for city in state.my_cities:
        if city.loyalty_per_turn < 0.0:
            turns_to_flip = city.loyalty / abs(city.loyalty_per_turn)
            if turns_to_flip <= 10.0:
                alerts.append(
                    GuardrailAlert(
                        code="LOYALTY_FLIP_RISK",
                        severity=AlertSeverity.CRITICAL if turns_to_flip <= 5.0 else AlertSeverity.HIGH,
                        title=f"도시 충성도 반란 임박 ({city.name})",
                        detail=f"충성도 {city.loyalty:.0f} ({city.loyalty_per_turn:+.1f}/턴, 약 {turns_to_flip:.1f}턴 후 이탈)",
                        recommended_fix="즉시 총독 배치(+8), 기념비 구매(+1), 쾌적도 상향 또는 주둔 정책 슬롯",
                        turn=t,
                        entity_id=city.city_id,
                        metrics={"turns_to_flip": round(turns_to_flip, 1)},
                    )
                )
        net_am = city.net_amenities
        if net_am <= -2:
            alerts.append(
                GuardrailAlert(
                    code="CITY_UNHAPPY_PENALTY",
                    severity=AlertSeverity.HIGH,
                    title=f"도시 쾌적도 페널티 ({city.name}: {net_am:+d})",
                    detail="전 산출량 -10% 이상 손실 발생 중",
                    recommended_fix="AI 미보유 사치자원 거래 구매, 유흥단지/콜로세움 또는 정책 카드 조정",
                    turn=t,
                    entity_id=city.city_id,
                    metrics={"net_amenities": float(net_am)},
                )
            )
        elif net_am in (2, 4):
            target_tier = "+10% 행복" if net_am == 2 else "+20% 황홀"
            alerts.append(
                GuardrailAlert(
                    code="AMENITY_THRESHOLD_NEAR",
                    severity=AlertSeverity.MEDIUM,
                    title=f"쾌적도 임계치 1 부족 ({city.name}: {net_am:+d})",
                    detail=f"쾌적도 +1 추가 시 {target_tier} 보너스 진입",
                    recommended_fix="저렴한 사치자원 구매/개선으로 산출 배수 점프 확보",
                    turn=t,
                    entity_id=city.city_id,
                )
            )

    # 12. Expansion Tempo Benchmark Check
    par = deity_par_targets(st)
    if st >= 35 and len(state.my_cities) < par.par_cities - 1.5:
        alerts.append(
            GuardrailAlert(
                code="EXPANSION_TEMPO_BEHIND",
                severity=AlertSeverity.HIGH,
                title=f"확장 템포 지연 (현재 {len(state.my_cities)}도시 vs 기준 {par.par_cities:.1f})",
                detail=f"T{t}(표준환산 T{st}) 신 난이도 표준 페이스 미달",
                recommended_fix="개척자 웨이브(식민지화+조상의 전당/기념비성) 또는 인접 문명 타이밍 정복 피벗 검토",
                turn=t,
                metrics={"cities": float(len(state.my_cities)), "par_cities": par.par_cities},
            )
        )

    # 13. Free Policy Change / Unspent Governor Titles
    if state.empire.can_change_policies_free:
        alerts.append(
            GuardrailAlert(
                code="FREE_POLICY_SWAP_AVAILABLE",
                severity=AlertSeverity.MEDIUM,
                title="무료 정책 카드 교체 가능",
                detail="이번 턴 정책 조합 델타 최적화 기회",
                recommended_fix="정책 델타 솔버로 현 생산·구획·봉건제 타이밍에 맞춰 카드 재배치",
                turn=t,
            )
        )

    alerts.sort(key=lambda a: (_SEVERITY_ORDER[a.severity], a.code))
    return alerts


def _is_tech_done(state: GameState, tech_type: str) -> bool:
    item = state.empire.techs.get(tech_type)
    return item is not None and item.completed


def _counter_victory_advice(victory_type: str) -> str:
    mapping = {
        "SCIENCE": "선두 문명 우주공항에 스파이 '로켓공학 방해' 즉시 투입 및 아군 레이저 가속",
        "CULTURE": "선두 문명 국경 개방 거부, 아군 문화 폭증(국내 관광객 방어), 독점 사치 타일 약탈 검토",
        "RELIGION": "이단심문관/사도 배치 또는 선전포고 후 군사 유닛으로 적 선교사·사도 이단 처단",
        "DIPLOMACY": "세계의회 외교 승리 -2점 안건 집중 투표 및 자유의 여신상 견제",
    }
    return mapping.get(victory_type, "라이벌 승리 진행도 정밀 점검 및 견제")
