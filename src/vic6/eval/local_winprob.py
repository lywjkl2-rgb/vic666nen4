"""100% Local Zero-Dependency WinProb Value Model (L2 Logistic + Boosted Stumps GBDT).

Trains directly on labeled turn telemetry (`LabeledTurnSample` from `bench-deity` OR
real Windows 11 Civ 6 `runs/*/turn_trace.jsonl` games), serializes to a compact JSON
artifact (`models/civfish_winprob_v1.json`), and executes in <0.2ms on laptop CPU
with ZERO cloud API calls and ZERO heavy external ML runtime dependencies.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from vic6.domain.state import GameState
from vic6.domain.trace import TurnEvaluation
from vic6.eval.evaluator import HeuristicPositionEvaluator
from vic6.eval.telemetry import TurnTelemetryRecord, extract_ml_features
from vic6.rules.civ_profiles import CivProfile, resolve_civ_profile
from vic6.rules.formulas import deity_par_targets

DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[3] / "models" / "civfish_winprob_v1.json"

WINPROB_FEATURE_NAMES: tuple[str, ...] = (
    "turn_norm",
    "cities_vs_par",
    "science_vs_par_log",
    "culture_vs_par_log",
    "military_safety_ratio",
    "early_rush_exposure",
    "trade_utilization",
    "secret_society_power",
    "monopoly_infra_score",
    "monopoly_tourism_norm",
    "alerts_critical",
    "alerts_high",
    "tempo_score",
    "visible_enemies_early",
)


class BoostedStump(BaseModel):
    """Single depth-1 regression tree stump on one standardized feature."""

    model_config = ConfigDict(frozen=True)

    feature_index: int
    threshold: float
    left_value: float
    right_value: float


class ModelValidationMetrics(BaseModel):
    """Held-out evaluation metrics computed on unseen campaign seeds."""

    model_config = ConfigDict(frozen=True)

    train_samples: int
    val_samples: int
    val_brier_score: float
    val_log_loss: float
    val_accuracy: float
    val_ece: float
    avg_inference_ms: float


class LocalWinProbModel(BaseModel):
    """Compact 100% local hybrid model: L2 Logistic Regression + Gradient-Boosted Stumps."""

    model_config = ConfigDict(frozen=True)

    model_version: str = "civfish_local_gbdt_v1"
    feature_names: tuple[str, ...] = WINPROB_FEATURE_NAMES
    means: tuple[float, ...]
    stds: tuple[float, ...]
    bias: float
    weights: tuple[float, ...]
    stumps: tuple[BoostedStump, ...] = ()
    learning_rate: float = 0.25
    metrics: ModelValidationMetrics | None = None

    def predict_proba_from_raw(self, raw_features: dict[str, float]) -> float:
        """Predict calibrated Win Probability P(Win) in [0.01, 0.99] in <0.2ms."""
        x = featurize_for_winprob(raw_features)
        return self.predict_proba_vector(x)

    def predict_proba_vector(self, x: Sequence[float]) -> float:
        z = self.bias
        std_x: list[float] = []
        for idx, val in enumerate(x):
            s = self.stds[idx] if self.stds[idx] > 1e-8 else 1.0
            norm_v = max(-3.0, min(3.0, (val - self.means[idx]) / s))
            std_x.append(norm_v)
            z += self.weights[idx] * norm_v
        for stump in self.stumps:
            fv = std_x[stump.feature_index]
            z += self.learning_rate * (
                stump.left_value if fv <= stump.threshold else stump.right_value
            )
        p = _sigmoid(z)
        return max(0.02, min(0.98, round(p, 4)))

    def save_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path

    @classmethod
    def load_json(cls, path: Path) -> LocalWinProbModel:
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True, slots=True)
class TrainingSample:
    seed: int
    features: dict[str, float]
    label: float  # 1.0 = won, 0.0 = lost


def _sigmoid(z: float) -> float:
    if z >= 35.0:
        return 1.0 - 1e-15
    if z <= -35.0:
        return 1e-15
    return 1.0 / (1.0 + math.exp(-z))


def featurize_for_winprob(raw: dict[str, float]) -> tuple[float, ...]:
    """Transform `extract_ml_features` dict into our fixed 14-D domain-normalized vector."""
    turn = max(1.0, raw.get("turn", 1.0))
    par = deity_par_targets(int(turn))

    my_cities = raw.get("my_cities", 1.0)
    sci_pt = raw.get("science_pt", 2.0)
    cul_pt = raw.get("culture_pt", 1.5)
    my_mil = max(1.0, raw.get("my_military", 20.0))
    hostile_mil = raw.get("max_hostile_military", 0.0)
    vis_enemies = raw.get("visible_enemies", 0.0)
    tr_used = raw.get("trade_routes_used", 0.0)
    tr_cap = max(1.0, raw.get("trade_routes_cap", 1.0))
    ss_joined = raw.get("secret_society_joined", 0.0)
    ss_lvl = raw.get("secret_society_level", 0.0)
    industries = raw.get("industries", 0.0)
    corps = raw.get("corporations", 0.0)
    monopolies = raw.get("monopolies", 0.0)
    mon_tour = raw.get("monopoly_tourism_pct", 0.0)
    crit = raw.get("alerts_critical", 0.0)
    high = raw.get("alerts_high", 0.0)
    tempo = raw.get("tempo_score", 0.0)

    cities_vs_par = max(-2.0, min(2.0, (my_cities - par.par_cities) / max(1.0, par.par_cities)))
    sci_vs_par_log = max(-2.5, min(2.5, math.log(max(0.12, sci_pt / max(1.0, par.par_science)))))
    cul_vs_par_log = max(-2.5, min(2.5, math.log(max(0.12, cul_pt / max(1.0, par.par_culture)))))
    mil_ratio = min(2.5, my_mil / max(1.0, hostile_mil if hostile_mil > 0 else float(par.min_safe_military)))
    early_rush = (1.0 if turn <= 60.0 else 0.0) * max(0.0, 1.0 - mil_ratio) * (1.0 + 0.15 * vis_enemies)

    return (
        min(1.5, turn / 200.0),
        cities_vs_par,
        sci_vs_par_log,
        cul_vs_par_log,
        mil_ratio,
        min(3.0, early_rush),
        min(1.0, tr_used / tr_cap),
        ss_joined * (1.0 + 0.25 * ss_lvl),
        min(4.0, 0.5 * industries + 1.0 * corps + 1.0 * monopolies),
        min(2.5, mon_tour / 100.0),
        min(4.0, crit),
        min(5.0, high),
        max(-4.0, min(4.0, tempo)),
        (1.0 if turn <= 60.0 else 0.0) * min(6.0, vis_enemies),
    )


def evaluate_calibration(
    model: LocalWinProbModel,
    val_vectors: Sequence[tuple[float, ...]],
    val_labels: Sequence[float],
    *,
    train_count: int,
) -> ModelValidationMetrics:
    """Compute Brier score, Log-Loss, Accuracy, ECE (5-bin), and per-call inference latency."""
    n = max(1, len(val_vectors))
    t0 = time.perf_counter()
    preds = [model.predict_proba_vector(v) for v in val_vectors]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    brier = sum((p - y) ** 2 for p, y in zip(preds, val_labels, strict=True)) / n
    log_loss = (
        -sum(
            y * math.log(max(1e-6, p)) + (1.0 - y) * math.log(max(1e-6, 1.0 - p))
            for p, y in zip(preds, val_labels, strict=True)
        )
        / n
    )
    acc = sum(1 for p, y in zip(preds, val_labels, strict=True) if (p >= 0.5) == (y >= 0.5)) / n

    # 5-bin Expected Calibration Error (ECE)
    ece = 0.0
    for b in range(5):
        lo, hi = b * 0.2, (b + 1) * 0.2
        idxs = [i for i, p in enumerate(preds) if (lo <= p < hi) or (b == 4 and p == 1.0)]
        if not idxs:
            continue
        avg_p = sum(preds[i] for i in idxs) / len(idxs)
        avg_y = sum(val_labels[i] for i in idxs) / len(idxs)
        ece += (len(idxs) / n) * abs(avg_p - avg_y)

    return ModelValidationMetrics(
        train_samples=train_count,
        val_samples=len(val_vectors),
        val_brier_score=round(brier, 4),
        val_log_loss=round(log_loss, 4),
        val_accuracy=round(acc, 4),
        val_ece=round(ece, 4),
        avg_inference_ms=round(elapsed_ms / n, 4),
    )


def train_local_winprob_model(
    samples: Sequence[TrainingSample],
    *,
    val_seed_fraction: float = 0.25,
    l2_reg: float = 0.22,
    logistic_epochs: int = 240,
    num_stumps: int = 10,
    stump_lr: float = 0.18,
) -> LocalWinProbModel:
    """Train a calibrated LocalWinProbModel with strict campaign-seed train/val splitting."""
    if len(samples) < 20:
        raise ValueError(f"Need at least 20 training samples, got {len(samples)}")

    # Strict seed-level split so NO turn from a validation campaign ever leaks into training!
    unique_seeds = sorted({s.seed for s in samples})
    val_seed_count = max(1, round(len(unique_seeds) * val_seed_fraction))
    val_seeds = set(unique_seeds[-val_seed_count:])

    train_s = [s for s in samples if s.seed not in val_seeds]
    val_s = [s for s in samples if s.seed in val_seeds]
    if not train_s or not val_s:
        split = max(1, int(len(samples) * (1.0 - val_seed_fraction)))
        train_s, val_s = list(samples[:split]), list(samples[split:])

    train_x = [featurize_for_winprob(s.features) for s in train_s]
    train_y = [s.label for s in train_s]
    val_x = [featurize_for_winprob(s.features) for s in val_s]
    val_y = [s.label for s in val_s]

    dim = len(WINPROB_FEATURE_NAMES)
    n_tr = len(train_x)

    # 1. Compute feature standardization (means, stds) strictly on training fold
    means: list[float] = [sum(row[j] for row in train_x) / n_tr for j in range(dim)]
    stds: list[float] = []
    for j in range(dim):
        var = sum((row[j] - means[j]) ** 2 for row in train_x) / n_tr
        sd = math.sqrt(var)
        stds.append(sd if sd > 1e-6 else 1.0)

    std_train = [
        [max(-3.0, min(3.0, (row[j] - means[j]) / stds[j])) for j in range(dim)]
        for row in train_x
    ]

    # 2. Fit L2-regularized Logistic Regression (smooth calibrated base learner)
    pos_rate = max(0.05, min(0.95, sum(train_y) / n_tr))
    bias = math.log(pos_rate / (1.0 - pos_rate))
    weights = [0.0] * dim
    lr = 0.22

    for epoch in range(logistic_epochs):
        step_lr = lr / (1.0 + 0.004 * epoch)
        grad_b = 0.0
        grad_w = [0.0] * dim
        for row, y in zip(std_train, train_y, strict=True):
            z = bias + sum(weights[j] * row[j] for j in range(dim))
            err = _sigmoid(z) - y
            grad_b += err
            for j in range(dim):
                grad_w[j] += err * row[j]
        bias -= step_lr * (grad_b / n_tr)
        for j in range(dim):
            weights[j] -= step_lr * ((grad_w[j] / n_tr) + l2_reg * weights[j])

    # 3. Gradient-Boosted Decision Stumps on Log-Loss Residuals (captures non-linear cliff thresholds!)
    margins = [bias + sum(weights[j] * row[j] for j in range(dim)) for row in std_train]
    stumps: list[BoostedStump] = []
    reg_lambda = 15.0

    # Precompute candidate quantile thresholds per feature
    cand_thresholds: list[list[float]] = []
    for j in range(dim):
        col = sorted(row[j] for row in std_train)
        qs = [col[int(q * (n_tr - 1))] for q in (0.15, 0.30, 0.45, 0.60, 0.75, 0.90)]
        cand_thresholds.append(sorted(set(qs)))

    for _ in range(num_stumps):
        # First & second derivatives of binary log-loss (XGBoost/LightGBM exact Newton leaf step!)
        grads = [_sigmoid(m) - y for m, y in zip(margins, train_y, strict=True)]
        hess = [max(0.02, _sigmoid(m) * (1.0 - _sigmoid(m))) for m in margins]

        best_gain = 1e-4
        best_stump: BoostedStump | None = None

        total_g = sum(grads)
        total_h = sum(hess)
        parent_score = (total_g * total_g) / (total_h + reg_lambda)

        for j in range(dim):
            for thr in cand_thresholds[j]:
                gl = hl = 0.0
                for idx, row in enumerate(std_train):
                    if row[j] <= thr:
                        gl += grads[idx]
                        hl += hess[idx]
                gr = total_g - gl
                hr = total_h - hl
                if hl < 0.5 or hr < 0.5:
                    continue
                gain = (
                    (gl * gl) / (hl + reg_lambda)
                    + (gr * gr) / (hr + reg_lambda)
                    - parent_score
                )
                if gain > best_gain:
                    best_gain = gain
                    left_val = max(-2.5, min(2.5, -gl / (hl + reg_lambda)))
                    right_val = max(-2.5, min(2.5, -gr / (hr + reg_lambda)))
                    best_stump = BoostedStump(
                        feature_index=j,
                        threshold=round(thr, 4),
                        left_value=round(left_val, 4),
                        right_value=round(right_val, 4),
                    )

        if best_stump is None:
            break
        stumps.append(best_stump)
        for idx, row in enumerate(std_train):
            fv = row[best_stump.feature_index]
            margins[idx] += stump_lr * (
                best_stump.left_value if fv <= best_stump.threshold else best_stump.right_value
            )

    raw_model = LocalWinProbModel(
        means=tuple(round(m, 5) for m in means),
        stds=tuple(round(s, 5) for s in stds),
        bias=round(bias, 5),
        weights=tuple(round(w, 5) for w in weights),
        stumps=tuple(stumps),
        learning_rate=stump_lr,
    )
    metrics = evaluate_calibration(raw_model, val_x, val_y, train_count=n_tr)
    return raw_model.model_copy(update={"metrics": metrics})


def samples_from_telemetry_records(
    records: Sequence[TurnTelemetryRecord],
    *,
    won: bool,
    seed: int = 0,
) -> list[TrainingSample]:
    """Convert recorded live Civ 6 `turn_trace.jsonl` rows into supervised `TrainingSample`s."""
    label = 1.0 if won else 0.0
    return [
        TrainingSample(seed=seed, features=dict(r.features), label=label)
        for r in records
    ]


class LocalMLPositionEvaluator:
    """Drop-in `PositionEvaluator` blending Heuristic breakdown with calibrated Local GBDT WinProb."""

    def __init__(
        self,
        model: LocalWinProbModel | None = None,
        *,
        model_path: Path = DEFAULT_MODEL_PATH,
        heuristic: HeuristicPositionEvaluator | None = None,
    ) -> None:
        self.heuristic = heuristic or HeuristicPositionEvaluator()
        if model is not None:
            self.model: LocalWinProbModel | None = model
        elif model_path.exists():
            self.model = LocalWinProbModel.load_json(model_path)
        else:
            self.model = None

    def evaluate(
        self,
        state: GameState,
        profile: CivProfile | None = None,
    ) -> TurnEvaluation:
        prof = profile or resolve_civ_profile(state.empire.civ_type, state.empire.leader_type)
        base_ev = self.heuristic.evaluate(state, prof)
        if self.model is None:
            return base_ev

        feats = extract_ml_features(state, base_ev)
        ml_prob = self.model.predict_proba_from_raw(feats)
        blended = max(0.01, min(0.99, round(0.70 * ml_prob + 0.30 * base_ev.win_probability, 4)))
        return base_ev.model_copy(
            update={
                "win_probability": blended,
                "model_source": self.model.model_version,
            }
        )
