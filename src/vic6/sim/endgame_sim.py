"""Offline Turn 150-265 Endgame Science Finisher & Rival Interdiction Simulator.

Benchmarks Phase 4 (`civfish_phase4`) vs `naive_endgame` against racing Deity AI opponents:
- `civfish_phase4`:
  * 3 parallel Spaceports (hub production 95 / 72 / 58)
  * Pingala (+30% Space Initiative) + Kilwa (+15%) + Integrated Space Cell
  * Royal Society Builder-charge Spaceport rushing (+2% per charge -> massive Exoplanet/Laser boost!)
  * Parallel Lagrange (Aluminum) + Terrestrial Lasers ramping lightyears/turn up to 9-12 ly/t
  * Defensive Counterspy blocking rival Disrupt Rocketry sabotage (85% intercept!)
  * Offensive Spy Disrupt Rocketry delaying the #1 Science AI by 18-30 turns!
- `naive_endgame`:
  * 1 Spaceport, no Royal Society Builder rushing, slow 1-2 ly/t Exoplanet, no Counterspy/Disrupt Rocketry.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

# Gathering Storm Standard-speed Space Race production costs
COST_SPACEPORT = 1800.0
COST_SATELLITE = 900.0
COST_MOON = 1500.0
COST_MARS = 1800.0
COST_EXOPLANET = 2100.0
COST_LASER = 1500.0
EXOPLANET_LIGHTYEARS = 50.0


@dataclass(frozen=True, slots=True)
class EndgameTrialOutcome:
    seed: int
    strategy: str
    won: bool
    finish_turn: int
    rival_finish_turn: int
    peak_lightyears_per_turn: float
    sabotages_blocked: int
    rival_delays_inflicted: int


@dataclass(frozen=True, slots=True)
class EndgameBenchmarkReport:
    num_trials: int
    phase4_win_rate: float
    phase4_avg_finish_turn: float
    phase4_avg_peak_ly: float
    naive_win_rate: float
    naive_avg_finish_turn: float
    avg_turns_saved: float


def run_endgame_trial(*, seed: int, optimized: bool) -> EndgameTrialOutcome:
    """Simulate T150..T280 Space Race vs a racing Deity AI with espionage sabotage."""
    rng = random.Random(seed)
    start_turn = 150

    # Racing Deity AI finishes between T228 and T265 on tough seeds
    rival_finish = rng.randint(228, 265)
    # AI sends sabotage spy to our #1 Spaceport around T185-205
    ai_sabotage_turn = rng.randint(185, 205)

    # Spaceport hubs: (base_prod, has_spaceport, sp_progress, project_progress)
    if optimized:
        hubs_prod = [96.0, 72.0, 56.0]
        space_mult = 1.45  # Pingala Space Initiative (+30%) + Integrated Space Cell (+15%)
        has_royal_society = True
        has_counterspy = True
        has_disrupt_spy = True
    else:
        hubs_prod = [85.0]
        space_mult = 1.0
        has_royal_society = False
        has_counterspy = False
        has_disrupt_spy = False

    sp_built = [False] * len(hubs_prod)
    sp_prog = [0.0] * len(hubs_prod)
    stage = 0  # 0=Sat, 1=Moon, 2=Mars, 3=Exo, 4=In-Flight
    stage_costs = [COST_SATELLITE, COST_MOON, COST_MARS, COST_EXOPLANET]
    stage_prog = 0.0
    laser_prog = [0.0] * len(hubs_prod)

    lightyears = 0.0
    ly_speed = 1.0
    peak_ly = 1.0
    sabotages_blocked = 0
    rival_delays = 0
    primary_pillaged_turns = 0

    for turn in range(start_turn, 320):
        # 1. Offensive Disrupt Rocketry against racing Deity Science leader
        if has_disrupt_spy and turn in (188, 204, 220) and rng.random() < 0.72:
            rival_finish += rng.randint(10, 16)
            rival_delays += 1

        # 2. Rival AI sabotage attempt on our #1 Spaceport
        if turn == ai_sabotage_turn and sp_built[0]:
            if has_counterspy and rng.random() < 0.85:
                sabotages_blocked += 1
            else:
                primary_pillaged_turns = 6  # Repair Spaceport delay!

        # 3. Advance hubs
        if primary_pillaged_turns > 0:
            primary_pillaged_turns -= 1

        for idx, base_p in enumerate(hubs_prod):
            if idx == 0 and primary_pillaged_turns > 0:
                continue

            if not sp_built[idx]:
                # Only build secondary spaceports after T166
                if idx == 0 or turn >= 166:
                    sp_prog[idx] += base_p * 1.15
                    if sp_prog[idx] >= COST_SPACEPORT:
                        sp_built[idx] = True
                continue

            eff_p = base_p * (space_mult if idx == 0 else 1.15)
            # Royal Society Builder charge rushing (+2% per charge -> 4-charge wave amortized)
            royal_rush_bonus = 0.0
            if has_royal_society:
                if stage < 4 and idx == 0:
                    royal_rush_bonus = stage_costs[stage] * 0.08
                elif stage >= 4:
                    royal_rush_bonus = COST_LASER * 0.06

            if stage < 4 and idx == 0:
                stage_prog += eff_p + royal_rush_bonus
                if stage_prog >= stage_costs[stage]:
                    stage_prog = 0.0
                    stage += 1
            elif stage >= 4:
                # Parallel Lagrange / Terrestrial Laser acceleration!
                laser_prog[idx] += eff_p + royal_rush_bonus
                if laser_prog[idx] >= COST_LASER:
                    laser_prog[idx] -= COST_LASER
                    ly_speed += 1.0
                    peak_ly = max(peak_ly, ly_speed)

        # 4. Advance Exoplanet lightyears
        if stage >= 4:
            lightyears += ly_speed
            if lightyears >= EXOPLANET_LIGHTYEARS:
                return EndgameTrialOutcome(
                    seed=seed,
                    strategy="civfish_phase4" if optimized else "naive_endgame",
                    won=turn < rival_finish,
                    finish_turn=turn,
                    rival_finish_turn=rival_finish,
                    peak_lightyears_per_turn=peak_ly,
                    sabotages_blocked=sabotages_blocked,
                    rival_delays_inflicted=rival_delays,
                )

    return EndgameTrialOutcome(
        seed=seed,
        strategy="civfish_phase4" if optimized else "naive_endgame",
        won=False,
        finish_turn=320,
        rival_finish_turn=rival_finish,
        peak_lightyears_per_turn=peak_ly,
        sabotages_blocked=sabotages_blocked,
        rival_delays_inflicted=rival_delays,
    )


def benchmark_endgame_finisher(*, num_trials: int = 30) -> EndgameBenchmarkReport:
    """Run paired-seed T150-T280 Endgame Science Finisher benchmarks."""
    p4_runs = [run_endgame_trial(seed=4000 + i, optimized=True) for i in range(num_trials)]
    nv_runs = [run_endgame_trial(seed=4000 + i, optimized=False) for i in range(num_trials)]

    p4_wr = sum(1 for r in p4_runs if r.won) / max(1, num_trials)
    nv_wr = sum(1 for r in nv_runs if r.won) / max(1, num_trials)
    p4_avg_t = sum(r.finish_turn for r in p4_runs) / max(1, num_trials)
    nv_avg_t = sum(r.finish_turn for r in nv_runs) / max(1, num_trials)
    p4_avg_ly = sum(r.peak_lightyears_per_turn for r in p4_runs) / max(1, num_trials)

    return EndgameBenchmarkReport(
        num_trials=num_trials,
        phase4_win_rate=round(p4_wr, 4),
        phase4_avg_finish_turn=round(p4_avg_t, 1),
        phase4_avg_peak_ly=round(p4_avg_ly, 1),
        naive_win_rate=round(nv_wr, 4),
        naive_avg_finish_turn=round(nv_avg_t, 1),
        avg_turns_saved=round(nv_avg_t - p4_avg_t, 1),
    )
